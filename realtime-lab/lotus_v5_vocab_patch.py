#!/usr/bin/env python3
"""Update only the inactive V5 candidate, never restart a service."""
import ast
from pathlib import Path
from datetime import datetime
import os
import tempfile

root = Path(__file__).resolve().parent
p = root / 'lotus_v5.py'
s = p.read_text(encoding='utf-8')
marker = 'LOTUS_V5_VOCAB_1'
if marker in s:
    print('V5 vocabulary patch already installed')
    raise SystemExit(0)
needle = 'enable_partials=True, emit_sentences=False,'
assert s.count(needle) == 1, 'Unexpected STT configuration; no changes made'
s = s.replace(needle, needle + '''
                # LOTUS_V5_VOCAB_1: recognition bias, not a price/weight mapping.
                additional_vocab=[
                    SpeechmaticsSTTService.AdditionalVocabEntry(content=term)
                    for term in (
                        'رابیتس', 'رابیتس لوتوس', 'فیلارک', 'سه چشمه',
                        'دویست گرمی', 'چهارصد و شصت گرمی',
                        'ششصد گرمی', 'ششصد و شصت گرمی', 'هفتصد و چهل گرمی',
                        'هشتصد و بیست گرمی', 'هشتصد و چهل گرمی',
                        'هشتصد و پنجاه گرمی', 'هشتصد و هشتاد گرمی',
                        'نهصد و هفتاد گرمی', 'هزار گرمی',
                        'هزار و صد و بیست گرمی', 'پانصد برگ',
                    )
                ],''')
start = s.index('async def probe():')
end = s.index('\n\ndef verify_probe():', start)
s = s[:start] + '''async def probe():
    """Live native STT and negative controls. No PBX/CRM/DB writes."""
    MARKER.unlink(missing_ok=True)
    await test_cancellation()
    log('V5 VOCAB PROBE',fingerprint()['pipecat'])
    cases = [
        ('سلام، قیمت رابیتس هشتصد و بیست گرمی چنده؟', 820, None),
        ('نه، رابیتس نهصد و هفتاد گرمی میخواستم.', 970, None),
        ('قیمت رابیتس دویست گرمی چنده؟', 200, None),
        ('رابیتس هشتصد و چهل گرمی میخواستم.', 840, None),
        ('هشتصد و بیست گرم میخواستم، پانصد برگ.', 820, 500),
    ]
    with tempfile.TemporaryDirectory(prefix='lotus-v5-') as tmp:
        clips=[await synthetic_pcm(t,Path(tmp),i) for i,(t,_,_) in enumerate(cases)]
    starts=[]; finals=[]; interrupted=asyncio.Event(); fake=None
    def begin():
        starts.append(time.monotonic()); log('PROBE USER START',len(starts))
        if fake is not None and not fake.done(): fake.cancel(); interrupted.set()
    def end(text):
        if text: finals.append(text); log('PROBE FINAL:',text)
    pipe=RealtimePipeline(begin,end)
    try:
        t0=time.monotonic()
        await pipe.start()
        log('PROBE PIPELINE START SECONDS',round(time.monotonic()-t0,3))
        async def feed(data):
            for i in range(0,len(data),FRAME):
                await pipe.audio(data[i:i+FRAME].ljust(FRAME,b'\\0')); await asyncio.sleep(.02)
        await feed(bytes(FRAME*15))
        from lotus_price_parser import _lotus_numbers,_lotus_weights,_lotus_qty
        failures=[]
        for i,(clip,(_,weight,qty)) in enumerate(zip(clips,cases)):
            before=len(finals)
            if i==1: fake=asyncio.create_task(asyncio.sleep(60))
            await feed(clip)
            await feed(bytes(FRAME*150))
            if len(finals)==before: await feed(bytes(FRAME*100))
            parts=finals[before:]
            text=' '.join(parts)
            normalized=_lotus_numbers(text)
            got=_lotus_weights(normalized)
            got_qty=_lotus_qty(normalized)
            ok=(len(parts)==1 and got==[weight] and (qty is None or got_qty==qty))
            log('PROBE CASE',i+1,'EXPECTED',weight,'GOT',got,'QTY',got_qty,'PASS' if ok else 'FAIL')
            if not ok: failures.append(i+1)
        if len(starts)<len(cases) or not interrupted.is_set():
            raise RuntimeError('PROBE_TURNS_OR_INTERRUPT_MISSING')
        if failures: raise RuntimeError('PROBE_WEIGHT_OR_QUANTITY_MISMATCH: '+str(failures))
        data={**fingerprint(),'passed_at':time.time()}
        MARKER.write_text(json.dumps(data)); MARKER.chmod(0o600)
        log('V5 PROBE PASS: five Persian cases, negative weights, quantity and cancellation signal')
    finally:
        if fake is not None:
            fake.cancel(); await asyncio.gather(fake,return_exceptions=True)
        await pipe.close()
''' + s[end:]
ast.parse(s)
compile(s, str(p), 'exec')
backup = root / 'backups' / ('v5-vocab-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
backup.mkdir(parents=True, mode=0o700)
(backup / p.name).write_bytes(p.read_bytes())
with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=root, delete=False) as f:
    f.write(s)
    tmp = Path(f.name)
os.chmod(tmp, p.stat().st_mode & 0o777)
os.replace(tmp,p)
(root/'.lotus-v5-probe.json').unlink(missing_ok=True)
print('V5 VOCAB PATCH OK; backup:',backup / p.name)
