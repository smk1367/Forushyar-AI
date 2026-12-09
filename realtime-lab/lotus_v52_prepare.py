#!/usr/bin/env python3
"""Build an isolated V5.2 candidate from V5.1. Never change running services."""
import ast
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent
source = ROOT / 'lotus_v5.py'
target = ROOT / 'lotus_v5_2.py'
s = source.read_text(encoding='utf-8')
if 'LOTUS_V5_VOCAB_1' not in s:
    raise SystemExit('Expected V5.1 source; no changes made')

def replace(old, new):
    global s
    if s.count(old) != 1:
        raise SystemExit('Unexpected V5.1 source structure; no changes made')
    s = s.replace(old, new, 1)

replace('from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies', '''from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams''')
replace("MARKER = ROOT / '.lotus-v5-probe.json'", "MARKER = ROOT / '.lotus-v52-probe.json'")
replace('turn_detection_mode=SpeechmaticsSTTService.TurnDetectionMode.VAD,', 'turn_detection_mode=SpeechmaticsSTTService.TurnDetectionMode.EXTERNAL,')
a = s.index('                # LOTUS_V5_VOCAB_1:')
b = s.index('\n            ),', a)
s = s[:a] + '''                # V5.2: Bias terminology only, not numbers or product weights.
                additional_vocab=[SpeechmaticsSTTService.AdditionalVocabEntry(content=x)
                    for x in ('رابیتس', 'لوتوس', 'فیلارک', 'سه چشمه')],''' + s[b:]
replace('params=LLMUserAggregatorParams(user_turn_strategies=ExternalUserTurnStrategies()),', '''params=LLMUserAggregatorParams(
                vad_analyzer=SileroVADAnalyzer(params=VADParams(start_secs=0.2, stop_secs=0.65)),
                user_turn_strategies=UserTurnStrategies(
                    stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.35)]),
            ),''')
a = s.index('async def probe():')
b = s.index('\n\ndef verify_probe():', a)
s = s[:a] + r'''async def legacy_reference(clip):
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


async def probe():
    """One native connection, same five utterances, strict turn/weight/qty checks."""
    MARKER.unlink(missing_ok=True)
    await test_cancellation()
    log('V5.2 SILERO PROBE',fingerprint()['pipecat'])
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
        clips=[await synthetic_pcm(t,Path(tmp),i) for i,(t,_,_) in enumerate(cases)]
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
        raise SystemExit('V5.2 NOT APPROVED; V4.2 unchanged')
    data={**fingerprint(),'passed_at':time.time()}
    MARKER.write_text(json.dumps(data)); MARKER.chmod(0o600)
    log('V5.2 PROBE PASS: five cases, strict turns, weights, quantity and cancellation')
''' + s[b:]
# Ensure candidate cannot be started via CLI without its own successful probe.
replace('else: asyncio.run(serve())', 'else:\n        verify_probe()\n        asyncio.run(serve())')
compile(s, str(target), 'exec')
if target.exists():
    if target.read_text(encoding='utf-8') == s:
        print('V5.2 candidate already prepared')
        raise SystemExit(0)
    raise SystemExit('Existing V5.2 differs; refusing overwrite')
with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=ROOT,delete=False) as f:
    f.write(s); tmp=Path(f.name)
os.chmod(tmp,0o600)
os.replace(tmp,target)
print('V5.2 CANDIDATE READY:',target.name,'; V4.2 and V5.1 untouched')
