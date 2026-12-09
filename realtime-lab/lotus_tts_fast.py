"""V4 TTS patch generator. Does not start or stop services."""
from pathlib import Path
import ast, sys, shutil, datetime, os

p=Path(sys.argv[1] if len(sys.argv)>1 else 'realtime_phone_managed.py')
s=p.read_text(encoding='utf-8')
if 'LOTUS TTS FAST V1' in s:
    raise SystemExit('Already patched')
tree=ast.parse(s)
f=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='speak')
assert 'TTS FIRST PCM:' in ast.get_source_segment(s,f) and 'vt.TURN.get()' in ast.get_source_segment(s,f), 'Unexpected TTS source'
old="""                    history.append({'role':'assistant','content':reply})
                    vt.phase('speaking'); await speak(writer,reply)
                    turn['played']=not task.done()"""
new="""                    vt.phase('speaking'); delivered=await speak(writer,reply)
                    turn['played']=bool(delivered and not task.done())
                    if turn['played']:
                        history.append({'role':'assistant','content':reply})"""
assert s.count(old)==1, 'Unexpected call source'
replacement='''# LOTUS TTS FAST V1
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
                    frame=e.partial.ljust(FRAME,b'\\0'); await send(frame); frames+=1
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
'''
lines=s.splitlines(keepends=True)
s=''.join(lines[:f.lineno-1])+replacement+'\n'+''.join(lines[f.end_lineno:])
s=s.replace(old,new)
compile(s,str(p),'exec')
backup=p.with_name(p.name+'.before-tts-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
shutil.copy2(p,backup)
tmp=p.with_name(p.name+'.tmp')
tmp.write_text(s,encoding='utf-8'); os.chmod(tmp,0o600); tmp.replace(p)
print('TTS PATCH SYNTAX OK; backup:',backup)
