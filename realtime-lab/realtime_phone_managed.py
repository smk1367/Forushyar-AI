from managed_voice import managed_answer, managed_greeting
import voice_telemetry as vt
import asyncio
import json
import os
import struct
import time
import collections
import numpy as np
import websockets
from websockets.exceptions import WebSocketException
import httpx
import edge_tts
from dotenv import load_dotenv
load_dotenv()
SM = os.environ['SPEECHMATICS_API_KEY']
GROQ = os.environ['GROQ_API_KEY']
HOST = '127.0.0.1'
PORT = 9073
FRAME = 320

def log(*args):
    if args and str(args[0]) in ('PARTIAL:', 'STT FINAL:', 'ANSWER:') and (os.getenv('LOG_TRANSCRIPTS') != '1'):
        return
    print(*args, flush=True)

def packet(kind, data=b''):
    return struct.pack('!BH', kind, len(data)) + data

async def read_audio(reader, queue):
    try:
        while True:
            h = await reader.readexactly(3)
            kind, size = struct.unpack('!BH', h)
            data = await reader.readexactly(size)
            if kind in (0, 255):
                break
            if kind == 16:
                for i in range(0, len(data), FRAME):
                    frame = data[i:i + FRAME]
                    if len(frame) == FRAME:
                        if queue.full():
                            queue.get_nowait()
                        queue.put_nowait(frame)
    except (EOFError, ConnectionError):
        pass
    finally:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(None)

# LOTUS TTS FAST V1
_TTS_CACHE = collections.OrderedDict()
_TTS_STATIC = {'ببخشید، لطفاً دوباره بفرمایید.', 'ببخشید، صداتون واضح نبود. دوباره بفرمایید.'}
_TTS_FALLBACK = __import__('pathlib').Path(__file__).with_name('tts-fallback.pcm')

async def speak(writer, text):
    start = time.monotonic()
    turn = vt.TURN.get()
    def first_pcm():
        log('TTS FIRST PCM:', round(time.monotonic()-start,3))
        if turn is not None: turn['tts_seconds']=vt.elapsed(start)
    async def send(frame):
        writer.write(packet(16,frame))
        await writer.drain()
        await asyncio.sleep(0.02)
    # Cache only exact, fixed phrases; no price or private conversation cache.
    cacheable = text in _TTS_STATIC
    if cacheable and text in _TTS_CACHE:
        log('TTS CACHE HIT'); first_pcm()
        pcm=_TTS_CACHE[text]
        for i in range(0,len(pcm),FRAME): await send(pcm[i:i+FRAME])
        return True
    proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-loglevel','error','-f','mp3','-probesize','4096','-analyzeduration','0','-i','pipe:0','-ac','1','-ar','8000','-f','s16le','pipe:1',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
    async def feed():
        first=True
        try:
            async for chunk in edge_tts.Communicate(text,'fa-IR-DilaraNeural').stream():
                if chunk['type']=='audio':
                    if first:
                        log('TTS EDGE FIRST AUDIO:',round(time.monotonic()-start,3)); first=False
                    proc.stdin.write(chunk['data']); await proc.stdin.drain()
        finally:
            proc.stdin.close()
    task=asyncio.create_task(feed())
    frames=0; saved=bytearray(); failed=False
    try:
        while True:
            try:
                frame=await asyncio.wait_for(proc.stdout.readexactly(FRAME),timeout=4.0 if frames else max(0.01,4.0-(time.monotonic()-start)))
            except asyncio.TimeoutError:
                log('TTS TIMEOUT', 'first' if not frames else 'stream'); failed=True; break
            except asyncio.IncompleteReadError as e:
                if e.partial:
                    if not frames: first_pcm()
                    frame=e.partial.ljust(FRAME,b'\0'); await send(frame); frames+=1
                    if cacheable: saved.extend(frame)
                try:
                    await asyncio.wait_for(asyncio.shield(task),timeout=1.0)
                    await asyncio.wait_for(proc.wait(),timeout=1.0)
                    failed=not frames or proc.returncode!=0
                except Exception as e:
                    log('TTS SOURCE ERROR',type(e).__name__); failed=True
                break
            if not frames: first_pcm()
            await send(frame); frames+=1
            if cacheable and len(saved)<320000: saved.extend(frame)
        if not failed:
            if cacheable and len(saved)==frames*FRAME and len(saved)<=320000:
                _TTS_CACHE[text]=bytes(saved)
            return True
        if turn is not None: turn['error']='tts_timeout_or_source'
        # Do not retry an already partially spoken answer or mark a fallback as delivered.
        task.cancel()
        if proc.returncode is None:
            try: proc.kill()
            except ProcessLookupError: pass
        if not frames:
            pcm=_TTS_FALLBACK.read_bytes()
            if pcm and len(pcm)%FRAME==0:
                log('TTS LOCAL FALLBACK'); first_pcm()
                for i in range(0,len(pcm),FRAME): await send(pcm[i:i+FRAME])
        return False
    finally:
        if not task.done(): task.cancel()
        if proc.returncode is None:
            try: proc.kill()
            except ProcessLookupError: pass
        await asyncio.gather(task,return_exceptions=True)
        await proc.wait()


class IdleTimeout(Exception): pass

async def recognize(queue):
    async with websockets.connect('wss://eu.rt.speechmatics.com/v2', additional_headers={'Authorization': 'Bearer ' + SM}, open_timeout=10) as ws:
        await ws.send(json.dumps({'message': 'StartRecognition', 'audio_format': {'type': 'raw', 'encoding': 'pcm_s16le', 'sample_rate': 8000}, 'transcription_config': {'language': 'fa', 'enable_partials': True, 'max_delay': 0.7}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if msg['message'] == 'RecognitionStarted':
                break
            if msg['message'] == 'Error':
                raise RuntimeError('STT_START_'+str(msg.get('type','unknown'))[:50])
        log('STT LIVE READY - SPEAK NOW')
        finals = []

        async def receive():
            async for raw in ws:
                msg = json.loads(raw)
                kind = msg.get('message')
                text = msg.get('metadata', {}).get('transcript', '')
                if kind == 'AddPartialTranscript' and text:
                    log('PARTIAL:', text)
                if kind == 'AddTranscript' and text:
                    finals.append(text)
                if kind == 'EndOfTranscript':
                    return
                if kind == 'Error':
                    raise RuntimeError('STT_'+str(msg.get('type','unknown'))[:50])
        task = asyncio.create_task(receive())
        pre = collections.deque(maxlen=20)
        started = False
        quiet = 0
        voiced = 0
        seq = 0
        frames = 0
        waiting_since=time.monotonic()
        try:
            while True:
                if not started and time.monotonic()-waiting_since > 25: raise IdleTimeout()
                try: frame = await asyncio.wait_for(queue.get(), 25)
                except asyncio.TimeoutError:
                    if not started: raise IdleTimeout()
                    raise
                if frame is None:
                    return None
                samples = np.frombuffer(frame, dtype='<i2').astype(np.float32)
                rms = float(np.sqrt(np.mean(samples * samples)))
                hot = rms > 170
                if not started:
                    pre.append(frame)
                    voiced = voiced + 1 if hot else 0
                    if voiced < 3:
                        continue
                    started = True
                    log('SPEECH START')
                    for item in pre:
                        await ws.send(item)
                        seq += 1
                    continue
                await ws.send(frame)
                seq += 1
                frames += 1
                quiet = 0 if hot else quiet + 1
                if quiet >= 25 or frames >= 750:
                    break
            turn=vt.TURN.get()
            if turn is not None: turn['audio_seconds']=round(seq*0.02,3)
            end = time.monotonic()
            await ws.send(json.dumps({'message': 'EndOfStream', 'last_seq_no': seq}))
            await asyncio.wait_for(task, 10)
            text = ' '.join(finals).strip()
            log('STT FINAL:', text)
            log('STT FINAL DELAY:', round(time.monotonic() - end, 3))
            if turn is not None: turn.update(stt_seconds=vt.elapsed(end),stt_success=True)
            return text
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

async def call(reader, writer):
    log('PHONE CONNECTED')
    s=vt.session_start(); st=time.monotonic(); token=vt.SESSION.set(s)
    queue=asyncio.Queue(maxsize=1500)
    task=asyncio.create_task(read_audio(reader,queue))
    history=[{'role':'system','content':''}]
    reason='disconnected'; turn=None; stt_failures=0
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            await speak(writer,await managed_greeting(client))
            while not task.done():
                # Avoid replaying speech/echo captured during the preceding response.
                while not queue.empty(): queue.get_nowait()
                if task.done(): break
                vt.phase('listening')
                turn={'user':'','assistant':'','played':False,'audio_seconds':0,'stt_model':'speechmatics-fa-realtime','stt_success':False}
                tok=vt.TURN.set(turn)
                try:
                    try:
                        text=await recognize(queue)
                    except IdleTimeout:
                        reason='idle'; break
                    except (WebSocketException,RuntimeError,OSError,asyncio.TimeoutError) as e:
                        turn['error']='stt'; s['turns'].append(turn)
                        log('STT RECOVERY',type(e).__name__,str(e)[:80] if isinstance(e,RuntimeError) else '')
                        stt_failures+=1
                        if task.done(): break
                        if stt_failures>=3:
                            reason='error'; break
                        # A failed recognition must not be treated as customer speech.
                        await speak(writer,'ببخشید، لطفاً دوباره بفرمایید.')
                        continue
                    if text is None: break
                    stt_failures=0
                    turn['user']=text[:2000]; s['turns'].append(turn)
                    if not text:
                        if task.done(): break
                        await speak(writer,'ببخشید، صداتون واضح نبود. دوباره بفرمایید.')
                        continue
                    vt.phase('thinking'); history.append({'role':'user','content':text})
                    started=time.monotonic(); reply=await managed_answer(client,history)
                    if turn.get('llm_seconds') is None: turn['llm_seconds']=vt.elapsed(started)
                    turn.setdefault('provider','local'); turn['assistant']=reply[:12000]
                    vt.phase('speaking'); delivered=await speak(writer,reply)
                    turn['played']=bool(delivered and not task.done())
                    if turn['played']:
                        history.append({'role':'assistant','content':reply})
                finally: vt.TURN.reset(tok)
    except (ConnectionError, asyncio.IncompleteReadError):
        log('PHONE PEER CLOSED')
    except asyncio.CancelledError:
        reason='disconnected'; raise
    except Exception as exc:
        reason='error'
        if turn is not None: turn['error']=turn.get('error') or 'call'
        log('CALL ERROR:',type(exc).__name__)
    finally:
        task.cancel(); await asyncio.gather(task,return_exceptions=True)
        writer.close()
        try: await writer.wait_closed()
        except OSError: pass
        try: vt.finish(s,st,reason)
        except Exception as e: log('AI ANALYTICS SPOOL ERROR',type(e).__name__)
        vt.SESSION.reset(token); log('PHONE DISCONNECTED')

async def main():
    server = await asyncio.start_server(call, HOST, PORT)
    log('REALTIME PHONE READY', HOST, PORT)
    jobs=[asyncio.create_task(vt.delivery_loop()),asyncio.create_task(vt.heartbeat_loop())]
    try:
        async with server:
            await server.serve_forever()
    finally:
        for job in jobs: job.cancel()
        await asyncio.gather(*jobs,return_exceptions=True)
if __name__=='__main__': asyncio.run(main())
