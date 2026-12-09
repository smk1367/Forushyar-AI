#!/usr/bin/env python3
"""Lotus V5 pilot: native Pipecat continuous Speechmatics STT + turn events.
Existing managed_voice.py and voice_telemetry.py remain authoritative.
No provisioning, no database writes during probe, no changes to V4 files.
"""
import argparse
import asyncio
import contextlib
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import signal
import struct
import tempfile
import time

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
from dotenv import load_dotenv
load_dotenv(ROOT / '.env')
import httpx
import edge_tts
from loguru import logger
# Native Pipecat debug logs can contain caller transcripts.
logger.remove()
logger.add(lambda m: print(str(m).rstrip(), flush=True), level='WARNING')
from pipecat.frames.frames import InputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.workers.runner import WorkerRunner
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMUserAggregator, LLMUserAggregatorParams
from pipecat.services.speechmatics.stt import SpeechmaticsSTTService
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
# V5.3: normalize spelling only, never infer missing numbers from the catalog.
import re
import lotus_price_parser as numeric_parser
_original_numbers = numeric_parser._lotus_numbers
_HUNDREDS = {
    'یک':'یکصد', 'دو':'دویست', 'سه':'سیصد', 'چهار':'چهارصد',
    'پنج':'پانصد', 'شش':'ششصد', 'شیش':'ششصد', 'هفت':'هفتصد',
    'هشت':'هشتصد', 'نه':'نهصد',
}
_HUNDREDS_PATTERN = re.compile(
    r'(?<!\w)('+'|'.join(_HUNDREDS)+r')[\s\u200c\u200d]+صد(?!\w)')

def normalized_numbers(text):
    text = _HUNDREDS_PATTERN.sub(lambda m: _HUNDREDS[m[1]], str(text))
    return _original_numbers(text)

# Only this process is affected. V4.2 files and running service are untouched.
numeric_parser._lotus_numbers = normalized_numbers
import managed_voice as sales
sales._lotus_numbers = normalized_numbers
import voice_telemetry as vt

FRAME = 320
RATE = 8000
VOICE = 'fa-IR-DilaraNeural'
MARKER = ROOT / '.lotus-v53-probe.json'
STATIC = {'ببخشید، لطفاً دوباره بفرمایید.', 'ببخشید، صداتون واضح نبود. دوباره بفرمایید.'}
CACHE = {}


def log(*args):
    print(*args, flush=True)


def packet(kind, data=b''):
    return struct.pack('!BH', kind, len(data)) + data


async def send_pcm(writer, pcm):
    for i in range(0, len(pcm), FRAME):
        writer.write(packet(16, pcm[i:i+FRAME].ljust(FRAME, b'\0')))
        await writer.drain()
        await asyncio.sleep(.02)


async def speak(writer, text):
    """Paced 8k PCM output; cancellation stops FFmpeg and Edge producer.
    Only fixed phrases are cached. A fallback is not a delivered answer.
    """
    start = time.monotonic()
    turn = vt.TURN.get()
    def first_pcm():
        log('TTS FIRST PCM:', round(time.monotonic()-start, 3))
        if turn is not None:
            turn['tts_seconds'] = vt.elapsed(start)
    if text in CACHE:
        first_pcm(); log('TTS CACHE HIT')
        await send_pcm(writer, CACHE[text]); return True
    proc = await asyncio.create_subprocess_exec(
        'ffmpeg', '-nostdin', '-loglevel', 'error', '-f', 'mp3',
        '-probesize', '4096', '-analyzeduration', '0', '-i', 'pipe:0',
        '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1',
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    async def feed():
        first = True
        try:
            async for item in edge_tts.Communicate(text, VOICE).stream():
                if item['type'] != 'audio': continue
                if first:
                    first = False
                    log('TTS EDGE FIRST AUDIO:', vt.elapsed(start))
                proc.stdin.write(item['data']); await proc.stdin.drain()
        finally:
            proc.stdin.close()
    producer = asyncio.create_task(feed())
    n = 0; saved = bytearray(); ok = False
    try:
        while True:
            try:
                raw = await asyncio.wait_for(proc.stdout.readexactly(FRAME),
                    timeout=4 if n else max(.01, 4-(time.monotonic()-start)))
            except asyncio.IncompleteReadError as exc:
                if exc.partial:
                    if not n: first_pcm()
                    raw = exc.partial.ljust(FRAME, b'\0')
                    await send_pcm(writer, raw); n += 1
                    if text in STATIC: saved.extend(raw)
                await asyncio.wait_for(asyncio.shield(producer), 1)
                await asyncio.wait_for(proc.wait(), 1)
                ok = bool(n and proc.returncode == 0)
                break
            if not n: first_pcm()
            await send_pcm(writer, raw); n += 1
            if text in STATIC and len(saved) < 320000: saved.extend(raw)
    except (asyncio.TimeoutError, RuntimeError, OSError) as exc:
        # Network errors must not be confused with a caller interruption.
        log('TTS SOURCE ERROR', type(exc).__name__)
    except asyncio.CancelledError:
        log('TTS INTERRUPTED'); raise
    except Exception as exc:
        log('TTS SOURCE ERROR', type(exc).__name__)
    finally:
        if not producer.done(): producer.cancel()
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError): proc.kill()
        await asyncio.gather(producer, return_exceptions=True)
        await proc.wait()
    if ok:
        if text in STATIC and len(saved) == n*FRAME and len(saved) <= 320000:
            CACHE[text] = bytes(saved)
        return True
    if turn is not None: turn['error'] = 'tts_timeout_or_source'
    fallback = ROOT/'tts-fallback.pcm'
    if not n and fallback.is_file():
        data = fallback.read_bytes()
        if data and len(data) <= 320000 and len(data)%FRAME == 0:
            log('TTS LOCAL FALLBACK'); first_pcm(); await send_pcm(writer, data)
    return False


class RealtimePipeline:
    """One Speechmatics agent connection per call, managed by Pipecat.
    The aggregator's user-turn events drive a cancellable sales/TTS adapter.
    """
    def __init__(self, on_start, on_stop):
        self.ready = asyncio.Event()
        self.closed = False
        self.task = None
        self.stt = SpeechmaticsSTTService(
            api_key=os.environ['SPEECHMATICS_API_KEY'], sample_rate=RATE,
            settings=SpeechmaticsSTTService.Settings(
                language='fa',
                turn_detection_mode=SpeechmaticsSTTService.TurnDetectionMode.EXTERNAL,
                enable_partials=True, emit_sentences=False,
                # V5.2: Bias terminology only, not numbers or product weights.
                additional_vocab=[SpeechmaticsSTTService.AdditionalVocabEntry(content=x)
                    for x in ('رابیتس', 'لوتوس', 'فیلارک', 'سه چشمه')],
            ),
        )
        self.user = LLMUserAggregator(
            LLMContext([{'role':'system','content':'Lotus turn aggregation only.'}]),
            params=LLMUserAggregatorParams(
                vad_analyzer=SileroVADAnalyzer(params=VADParams(start_secs=0.2, stop_secs=0.65)),
                user_turn_strategies=UserTurnStrategies(
                    stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.35)]),
            ),
        )
        @self.user.event_handler('on_user_turn_started')
        async def started(aggregator, strategy):
            if not self.closed: on_start()
        @self.user.event_handler('on_user_turn_stopped')
        async def stopped(aggregator, strategy, message):
            if not self.closed: on_stop((message.content or '').strip())
        self.worker = PipelineWorker(Pipeline([self.stt, self.user]),
            params=PipelineParams(audio_in_sample_rate=RATE, audio_out_sample_rate=RATE),
            idle_timeout_secs=300)
        @self.worker.event_handler('on_pipeline_started')
        async def ready(worker, frame):
            self.ready.set(); log('PIPECAT PIPELINE READY')
        self.runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)

    async def start(self):
        await self.runner.add_workers(self.worker)
        self.task = asyncio.create_task(self.runner.run())
        wait = asyncio.create_task(self.ready.wait())
        try:
            done, _ = await asyncio.wait({wait, self.task}, timeout=25, return_when=asyncio.FIRST_COMPLETED)
            if wait not in done or self.task.done():
                raise RuntimeError('PIPECAT_START_FAILED')
        finally:
            wait.cancel(); await asyncio.gather(wait, return_exceptions=True)

    async def audio(self, frame):
        if self.closed or self.task is None or self.task.done():
            raise RuntimeError('PIPECAT_PIPELINE_CLOSED')
        await self.worker.queue_frame(InputAudioRawFrame(audio=frame, sample_rate=RATE, num_channels=1))

    async def close(self):
        self.closed = True
        if self.task is None: return
        if not self.task.done():
            with contextlib.suppress(Exception): await asyncio.wait_for(self.worker.cancel(), 5)
        try: await asyncio.wait_for(asyncio.shield(self.task), 8)
        except Exception:
            self.task.cancel(); await asyncio.gather(self.task, return_exceptions=True)


class Conversation:
    """Keeps a single cancellable output job per call. No queued old speech."""
    def __init__(self, client, writer, session):
        self.client, self.writer, self.session = client, writer, session
        self.history = [{'role':'system','content':''}]
        self.generation = 0
        self.current = None
        self.jobs = set()
        self.output = asyncio.Lock()
        self.closed = False
        self.started = None
        self.last_activity = time.monotonic()
        self.user_speaking = False
        self.phase = 'greeting'
    def set_phase(self, phase):
        self.phase = phase
        # event callbacks and answer jobs can have different contextvar scopes.
        if self.session['id'] in vt.ACTIVE:
            vt.ACTIVE[self.session['id']]['phase'] = phase
    def cancel_output(self):
        self.generation += 1
        if self.current and not self.current.done() and not self.current.cancelling():
            log('BARGE IN: cancel', self.phase)
            self.current.cancel()
    def spawn(self, coroutine):
        self.current = asyncio.create_task(coroutine)
        self.jobs.add(self.current)
        def finished(job):
            self.jobs.discard(job)
            if not job.cancelled():
                error = job.exception()
                if error is not None: log('V5 OUTPUT ERROR', type(error).__name__)
        self.current.add_done_callback(finished)
    def greeting(self):
        if self.generation or self.closed: return
        self.spawn(self.say_greeting(self.generation))
    async def say_greeting(self, generation):
        token = vt.SESSION.set(self.session)
        try:
            text = await sales.managed_greeting(self.client)
            async with self.output:
                if generation == self.generation and not self.closed:
                    await speak(self.writer, text)
        finally:
            if generation == self.generation and not self.closed: self.set_phase('listening')
            self.last_activity = time.monotonic()
            vt.SESSION.reset(token)
    def start_turn(self):
        if self.closed: return
        self.last_activity = self.started = time.monotonic()
        self.user_speaking = True
        self.cancel_output(); self.set_phase('listening')
        log('V5 USER TURN START')
    def stop_turn(self, text):
        if self.closed: return
        now = time.monotonic(); self.last_activity = now
        self.user_speaking = False
        duration = max(0, now-(self.started or now)); self.started = None
        if not text: return
        if len(self.session['turns']) >= 100: return
        self.cancel_output()
        # Text is committed only when the aggregator finalizes the turn.
        self.history.append({'role':'user','content':text[:2000]})
        turn = {'user':text[:2000], 'assistant':'', 'played':False,
                'audio_seconds':0, 'stt_model':'speechmatics-agent-linden-1-fa', 'stt_success':True}
        # No exact end-of-speech measurement is available from this callback.
        # Do not write the full turn duration as STT latency or billable audio.
        self.session['turns'].append(turn)
        log('V5 USER TURN FINAL', 'chars',len(text),'turn_seconds',round(duration,3))
        self.set_phase('thinking')
        self.spawn(self.reply(self.generation, turn))
    async def reply(self, generation, turn):
        st = vt.SESSION.set(self.session); tt = vt.TURN.set(turn)
        began = time.monotonic()
        try:
            work = [dict(m) for m in self.history]
            answer = await sales.managed_answer(self.client, work)
            if generation != self.generation or self.closed: return
            turn.setdefault('llm_seconds', vt.elapsed(began)); turn.setdefault('provider','local')
            turn['assistant'] = answer[:12000]
            self.history = work  # preserve revision reset performed by managed_answer
            async with self.output:
                if generation != self.generation or self.closed: return
                self.set_phase('speaking')
                # The current V4 sales engine validates a whole reply before playback.
                delivered = await speak(self.writer, answer)
                if delivered and generation == self.generation and not self.closed:
                    turn['played'] = True
                    self.history.append({'role':'assistant','content':answer})
        except asyncio.CancelledError:
            turn['error'] = 'interrupted'; turn['played'] = False; raise
        except Exception as exc:
            turn['error'] = 'output'; log('V5 REPLY ERROR',type(exc).__name__)
        finally:
            self.last_activity = time.monotonic()
            if generation == self.generation and not self.closed: self.set_phase('listening')
            vt.TURN.reset(tt); vt.SESSION.reset(st)
    async def close(self):
        self.closed = True; self.generation += 1
        for job in list(self.jobs):
            if not job.done() and not job.cancelling(): job.cancel()
        if self.jobs: await asyncio.gather(*list(self.jobs), return_exceptions=True)


async def read_audio(reader, q):
    """Read inbound AudioSocket even while outgoing TTS is playing."""
    try:
        while True:
            h = await reader.readexactly(3); kind, size = struct.unpack('!BH', h)
            data = await reader.readexactly(size)
            if kind in (0, 255): return
            if kind != 16: continue
            if len(data)%2: raise ValueError('ODD_PCM_SIZE')
            for i in range(0, len(data), FRAME):
                frame=data[i:i+FRAME]
                if frame:
                    # Bounded queue. Prefer an explicit failure over silently losing words.
                    await asyncio.wait_for(q.put(frame), 2)
    except (asyncio.IncompleteReadError, ConnectionError): pass
    finally:
        # The main call loop monitors reader completion separately.
        with contextlib.suppress(asyncio.QueueFull): q.put_nowait(None)


async def pump(pipeline, q):
    while True:
        frame = await q.get()
        if frame is None: return
        await pipeline.audio(frame)


async def call(reader, writer):
    # Asterisk dialplan already limits active calls; add server-side guard.
    if vt.ACTIVE:
        writer.close(); return
    s = vt.session_start(); begin = time.monotonic(); token = vt.SESSION.set(s)
    q = asyncio.Queue(maxsize=400)  # at most 8 seconds of 20 ms telephone frames
    read_job = asyncio.create_task(read_audio(reader, q))
    pipe = None; conv = None; pump_job = None; reason = 'disconnected'
    log('PHONE CONNECTED V5')
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            conv = Conversation(client,writer,s)
            pipe = RealtimePipeline(conv.start_turn, conv.stop_turn)
            await pipe.start()
            pump_job = asyncio.create_task(pump(pipe,q))
            conv.greeting()
            while True:
                done,_ = await asyncio.wait({read_job,pump_job,pipe.task},timeout=.5,return_when=asyncio.FIRST_COMPLETED)
                if done:
                    for job in done: job.result()
                    if pipe.task in done and read_job not in done: reason='error'
                    break
                if conv.phase == 'listening' and not conv.user_speaking and time.monotonic()-conv.last_activity > 30:
                    reason='idle'; break
                if time.monotonic()-begin > 300: break
            await conv.close()
    except asyncio.CancelledError: raise
    except Exception as exc:
        reason='error'; log('V5 CALL ERROR',type(exc).__name__,str(exc)[:80] if isinstance(exc,RuntimeError) else '')
    finally:
        if conv is not None: await conv.close()
        for job in (read_job,pump_job):
            if job is not None and not job.done(): job.cancel()
        await asyncio.gather(*[j for j in (read_job,pump_job) if j is not None],return_exceptions=True)
        if pipe is not None: await pipe.close()
        writer.close()
        with contextlib.suppress(Exception): await writer.wait_closed()
        try: vt.finish(s,begin,reason)
        except Exception as exc: log('AI ANALYTICS SPOOL ERROR',type(exc).__name__)
        finally: vt.ACTIVE.pop(s['id'],None); vt.SESSION.reset(token)
        log('PHONE DISCONNECTED V5')


async def serve():
    server = await asyncio.start_server(call,'127.0.0.1',9073)
    log('LOTUS V5 PIPECAT READY 127.0.0.1:9073 MODEL',vt.MODEL)
    jobs=[asyncio.create_task(vt.delivery_loop()),asyncio.create_task(vt.heartbeat_loop())]
    stop=asyncio.Event()
    for sig in (signal.SIGTERM,signal.SIGINT): asyncio.get_running_loop().add_signal_handler(sig,stop.set)
    try:
        async with server: await stop.wait()
    finally:
        for job in jobs: job.cancel()
        await asyncio.gather(*jobs,return_exceptions=True)


def fingerprint():
    return {'sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'pipecat':importlib.metadata.version('pipecat-ai'),
            'price_parser_sha256':hashlib.sha256((ROOT/'lotus_price_parser.py').read_bytes()).hexdigest(),
            'sales_sha256':hashlib.sha256((ROOT/'managed_voice.py').read_bytes()).hexdigest()}


async def synthetic_pcm(text, directory, index):
    mp3=directory/f'{index}.mp3'; pcm=directory/f'{index}.pcm'
    await asyncio.wait_for(edge_tts.Communicate(text,VOICE).save(str(mp3)),25)
    proc=await asyncio.create_subprocess_exec('ffmpeg','-y','-loglevel','error','-i',str(mp3),'-ac','1','-ar','8000','-f','s16le',str(pcm))
    await proc.wait()
    if proc.returncode: raise RuntimeError('PROBE_FFMPEG')
    data=pcm.read_bytes()
    if not data: raise RuntimeError('PROBE_EMPTY_AUDIO')
    return data


async def test_cancellation():
    """Test the actual answer scheduler with mocked sales and sound, no network."""
    global speak
    original_speak, original_answer = speak, sales.managed_answer
    started = asyncio.Event(); stopped = asyncio.Event(); done = asyncio.Event()
    async def mock_answer(client, history):
        return 'reply:' + history[-1]['content']
    async def mock_speak(writer, text):
        if text == 'reply:first':
            started.set()
            try: await asyncio.sleep(30)
            finally: stopped.set()
        else: done.set()
        return True
    speak, sales.managed_answer = mock_speak, mock_answer
    s = {'id':'local-self-test','turns':[]}
    c = Conversation(None,None,s)
    try:
        c.start_turn(); c.stop_turn('first')
        await asyncio.wait_for(started.wait(), 2)
        c.start_turn()
        await asyncio.wait_for(stopped.wait(), 2)
        c.stop_turn('second')
        await asyncio.wait_for(done.wait(), 2)
        await asyncio.sleep(0)
        assert not s['turns'][0]['played'] and s['turns'][0]['error']=='interrupted'
        assert s['turns'][1]['played']
        assert not any(m['content']=='reply:first' for m in c.history)
        assert any(m['content']=='reply:second' for m in c.history)
        log('V5 SELF TEST PASS: cancellation and history')
    finally:
        await c.close()
        speak, sales.managed_answer = original_speak, original_answer


async def legacy_reference(clip):
    """Same 8k PCM, original V4 transcription API, no writes or calls."""
    import websockets
    async with websockets.connect('wss://eu.rt.speechmatics.com/v2',
        additional_headers={'Authorization':'Bearer '+os.environ['SPEECHMATICS_API_KEY']},
        open_timeout=10) as ws:
        await ws.send(json.dumps({'message':'StartRecognition',
            'audio_format':{'type':'raw','encoding':'pcm_s16le','sample_rate':RATE},
            'transcription_config':{'language':'fa','enable_partials':True,'max_delay':0.7}}))
        while True:
            m=json.loads(await asyncio.wait_for(ws.recv(),10))
            if m['message']=='RecognitionStarted': break
            if m['message']=='Error': raise RuntimeError('LEGACY_START_'+str(m.get('type','unknown'))[:60])
        parts=[]
        async def receive():
            async for item in ws:
                m=json.loads(item)
                if m['message']=='AddTranscript':
                    text=m.get('metadata',{}).get('transcript','')
                    if text: parts.append(text)
                elif m['message']=='EndOfTranscript': return
                elif m['message']=='Error': raise RuntimeError('LEGACY_STT_ERROR')
            raise RuntimeError('LEGACY_SOCKET_CLOSED')
        reader=asyncio.create_task(receive())
        try:
            data=bytes(FRAME*15)+clip
            data=data.ljust((len(data)+FRAME-1)//FRAME*FRAME,b'\0')+bytes(FRAME*25)
            seq=0
            for i in range(0,len(data),FRAME):
                if reader.done(): reader.result(); raise RuntimeError('LEGACY_EARLY_END')
                await ws.send(data[i:i+FRAME]); seq+=1
                await asyncio.sleep(.02)
            sent=time.monotonic()
            await ws.send(json.dumps({'message':'EndOfStream','last_seq_no':seq}))
            await asyncio.wait_for(reader,12)
            return ' '.join(parts),round(time.monotonic()-sent,3)
        finally:
            if not reader.done(): reader.cancel()
            await asyncio.gather(reader,return_exceptions=True)


def check_normalizer():
    checks = [
        ('هشت صد و بیست گرم. میخواستم پانصد برگ.', [820], 500),
        ('هشت‌صد و بیست گرم', [820], None),
        ('قیمت رابیتس دویست گرمی چنده؟', [200], None),
        ('رابیتس هشت صد و چهل گرمی میخواستم', [840], None),
        ('نه صد و هفتاد گرم', [970], None),
        ('هشتصد گرم', [800], None),
        ('قیمت 200 200 گرمی چنده؟', [200], None),
        ('پونصد برگ', [], 500),
    ]
    for text, expected, qty in checks:
        value = normalized_numbers(text)
        got = numeric_parser._lotus_weights(value)
        got_qty = numeric_parser._lotus_qty(value)
        if (got, got_qty) != (expected, qty):
            raise RuntimeError('NORMALIZER_CHECK_FAILED: '+repr((text,value,got,got_qty)))
    log('V5.3 NORMALIZER PASS',len(checks))


async def sample_pcm(text, directory, index):
    # Optional five labelled human recordings; no production call recording.
    audio_dir = os.getenv('LOTUS_V53_AUDIO_DIR')
    if not audio_dir:
        return await synthetic_pcm(text,directory,index)
    source = Path(audio_dir).expanduser()/f'{index+1}.wav'
    if not source.is_file() or source.stat().st_size > 10*1024*1024:
        raise RuntimeError('Missing or oversized sample '+str(index+1))
    proc = await asyncio.create_subprocess_exec(
        'ffmpeg','-nostdin','-loglevel','error','-i',str(source),
        '-t','21','-ac','1','-ar',str(RATE),'-f','s16le','pipe:1',
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        pcm,_ = await asyncio.wait_for(proc.communicate(),15)
    finally:
        if proc.returncode is None:
            proc.kill(); await proc.wait()
    if proc.returncode or not 3200 <= len(pcm) <= RATE*2*20:
        raise RuntimeError('Bad audio sample '+str(index+1))
    return pcm


async def groq_reference(client,clip,model):
    import io,wave
    b=io.BytesIO()
    with wave.open(b,'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(clip)
    start=time.monotonic()
    r=await client.post('https://api.groq.com/openai/v1/audio/transcriptions',
        headers={'Authorization':'Bearer '+os.environ['GROQ_API_KEY']},
        files={'file':('probe.wav',b.getvalue(),'audio/wav')},
        data={'model':model,'language':'fa','temperature':'0','response_format':'json'},timeout=20)
    if r.status_code!=200:
        raise RuntimeError('GROQ_HTTP_'+str(r.status_code))
    return str(r.json()['text']),round(time.monotonic()-start,3)


async def probe():
    """One native connection, same five utterances, strict turn/weight/qty checks."""
    MARKER.unlink(missing_ok=True)
    await test_cancellation()
    check_normalizer()
    log('V5.3 SILERO PROBE',fingerprint()['pipecat'], 'HUMAN' if os.getenv('LOTUS_V53_AUDIO_DIR') else 'SYNTHETIC')
    cases=[
        ('سلام، قیمت رابیتس هشتصد و بیست گرمی چنده؟',820,None),
        ('نه، رابیتس نهصد و هفتاد گرمی میخواستم.',970,None),
        ('قیمت رابیتس دویست گرمی چنده؟',200,None),
        ('رابیتس هشتصد و چهل گرمی میخواستم.',840,None),
        ('هشتصد و بیست گرم میخواستم، پانصد برگ.',820,500),
    ]
    from lotus_price_parser import _lotus_numbers,_lotus_weights,_lotus_qty
    def check(text,weight,qty):
        normalized=_lotus_numbers(text)
        got=_lotus_weights(normalized); got_qty=_lotus_qty(normalized)
        return got,got_qty,got==[weight] and got_qty==qty
    with tempfile.TemporaryDirectory(prefix='lotus-v52-') as tmp:
        clips=[await sample_pcm(t,Path(tmp),i) for i,(t,_,_) in enumerate(cases)]
    starts=[]; finals=[]; interrupted=asyncio.Event(); fake=None; failures=[]
    def begin():
        starts.append(time.monotonic()); log('PROBE USER START',len(starts))
        if fake is not None and not fake.done(): fake.cancel(); interrupted.set()
    def end(text):
        if text: finals.append((time.monotonic(),text)); log('PROBE FINAL:',text)
    pipe=None
    try:
        pipe=RealtimePipeline(begin,end)
        t0=time.monotonic(); await pipe.start()
        log('PROBE PIPELINE START SECONDS',round(time.monotonic()-t0,3))
        async def feed(data):
            for i in range(0,len(data),FRAME):
                await pipe.audio(data[i:i+FRAME].ljust(FRAME,b'\0')); await asyncio.sleep(.02)
        await feed(bytes(FRAME*25))
        for i,(clip,(_,weight,qty)) in enumerate(zip(clips,cases)):
            before=len(finals); before_starts=len(starts)
            if i==1: fake=asyncio.create_task(asyncio.sleep(60))
            await feed(clip); clip_end=time.monotonic()
            # Fixed inter-case silence avoids attributing delayed tails to the next case.
            await feed(bytes(FRAME*200))
            if len(finals)==before: await feed(bytes(FRAME*150))
            parts=finals[before:]; nstarts=len(starts)-before_starts
            text=' '.join(x[1] for x in parts)
            got,got_qty,numeric_ok=check(text,weight,qty)
            turn_ok=len(parts)==1 and nstarts==1
            lag=round(parts[-1][0]-clip_end,3) if parts else None
            log('CASE',i+1,'EXPECTED',weight,qty,'GOT',got,got_qty,
                'NUMERIC', 'PASS' if numeric_ok else 'FAIL',
                'TURNS',nstarts,len(parts),'TURN_CHECK','PASS' if turn_ok else 'FAIL',
                'AFTER_CLIP_SECONDS',lag)
            if not (numeric_ok and turn_ok): failures.append(i+1)
        if not interrupted.is_set(): failures.append('interruption')
    except Exception as exc:
        log('V5.2 PIPELINE TEST ERROR',type(exc).__name__,str(exc)[:120] if isinstance(exc,RuntimeError) else '')
        failures.append('pipeline')
    finally:
        if fake is not None:
            fake.cancel(); await asyncio.gather(fake,return_exceptions=True)
        if pipe is not None: await pipe.close()
    if failures:
        log('V5.2 FAILED CASES',failures,'; comparing original V4 STT on identical audio')
        for i,(clip,(_,weight,qty)) in enumerate(zip(clips,cases)):
            try:
                text,lag=await asyncio.wait_for(legacy_reference(clip),45)
                got,got_qty,ok=check(text,weight,qty)
                log('LEGACY CASE',i+1,'EXPECTED',weight,qty,'GOT',got,got_qty,
                    'PASS' if ok else 'FAIL','FINAL_DELAY',lag,'TEXT',text)
            except Exception as exc:
                log('LEGACY CASE',i+1,'ERROR',type(exc).__name__)
        if os.getenv('LOTUS_V53_GROQ_COMPARE')=='1':
            async with httpx.AsyncClient(timeout=20) as client:
                for model in ('whisper-large-v3','whisper-large-v3-turbo'):
                    for i,(clip,(_,weight,qty)) in enumerate(zip(clips,cases)):
                        try:
                            text,lag=await groq_reference(client,clip,model)
                            got,got_qty,ok=check(text,weight,qty)
                            log('GROQ CASE',model,i+1,'EXPECTED',weight,qty,'GOT',got,got_qty,
                                'PASS' if ok else 'FAIL','REQUEST_SECONDS',lag,'TEXT',text)
                        except Exception as exc:
                            log('GROQ CASE',model,i+1,'ERROR',str(exc) if isinstance(exc,RuntimeError) and str(exc).startswith('GROQ_HTTP_') else type(exc).__name__)
        raise SystemExit('V5.3 NOT APPROVED; V4.2 unchanged')
    data={**fingerprint(),'passed_at':time.time()}
    MARKER.write_text(json.dumps(data)); MARKER.chmod(0o600)
    log('V5.3 PROBE PASS: five cases, strict turns, weights, quantity and cancellation')


def verify_probe():
    data=json.loads(MARKER.read_text())
    if any(data.get(k)!=v for k,v in fingerprint().items()) or not 0 <= time.time()-data['passed_at'] < 86400:
        raise SystemExit('V5 probe missing, stale, or code changed. Run --probe again.')
    log('V5 PROBE VERIFIED')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    g=parser.add_mutually_exclusive_group(required=True)
    g.add_argument('--probe',action='store_true'); g.add_argument('--serve',action='store_true'); g.add_argument('--verify-probe',action='store_true')
    args=parser.parse_args()
    if args.verify_probe: verify_probe()
    elif args.probe: asyncio.run(probe())
    else:
        verify_probe()
        asyncio.run(serve())
