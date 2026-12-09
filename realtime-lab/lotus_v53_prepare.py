#!/usr/bin/env python3
"""Build inactive V5.3: exact Persian orthography normalization and STT A/B probe."""
import os
from pathlib import Path
import tempfile

root = Path(__file__).resolve().parent
source = root / 'lotus_v5_2.py'
target = root / 'lotus_v5_3.py'
s = source.read_text(encoding='utf-8')
if 'V5.2 SILERO PROBE' not in s or 'V5.2 NOT APPROVED' not in s:
    raise SystemExit('Expected V5.2 candidate. No changes made.')

def replace(old, new):
    global s
    if s.count(old) != 1:
        raise SystemExit('Unexpected source layout: '+old[:70])
    s = s.replace(old, new, 1)

replace('import managed_voice as sales', r'''# V5.3: normalize spelling only, never infer missing numbers from the catalog.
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
sales._lotus_numbers = normalized_numbers''')
replace("MARKER = ROOT / '.lotus-v52-probe.json'", "MARKER = ROOT / '.lotus-v53-probe.json'")
replace("'pipecat':importlib.metadata.version('pipecat-ai')}", "'pipecat':importlib.metadata.version('pipecat-ai'),\n            'price_parser_sha256':hashlib.sha256((ROOT/'lotus_price_parser.py').read_bytes()).hexdigest(),\n            'sales_sha256':hashlib.sha256((ROOT/'managed_voice.py').read_bytes()).hexdigest()}")
replace('async def probe():', r'''def check_normalizer():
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


async def probe():''')
replace("log('V5.2 SILERO PROBE',fingerprint()['pipecat'])", "check_normalizer()\n    log('V5.3 SILERO PROBE',fingerprint()['pipecat'], 'HUMAN' if os.getenv('LOTUS_V53_AUDIO_DIR') else 'SYNTHETIC')")
replace('clips=[await synthetic_pcm(t,Path(tmp),i) for i,(t,_,_) in enumerate(cases)]', 'clips=[await sample_pcm(t,Path(tmp),i) for i,(t,_,_) in enumerate(cases)]')
replace("        raise SystemExit('V5.2 NOT APPROVED; V4.2 unchanged')", r'''        if os.getenv('LOTUS_V53_GROQ_COMPARE')=='1':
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
        raise SystemExit('V5.3 NOT APPROVED; V4.2 unchanged')''')
replace("log('V5.2 PROBE PASS: five cases, strict turns, weights, quantity and cancellation')", "log('V5.3 PROBE PASS: five cases, strict turns, weights, quantity and cancellation')")
compile(s,str(target),'exec')
if target.exists():
    if target.read_text(encoding='utf-8')==s:
        print('V5.3 candidate already prepared'); raise SystemExit(0)
    raise SystemExit('Existing V5.3 differs; refusing overwrite')
with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=root,delete=False) as f:
    f.write(s); tmp=Path(f.name)
os.chmod(tmp,0o600)
os.replace(tmp,target)
print('V5.3 CANDIDATE READY:',target.name,'; running services untouched')
