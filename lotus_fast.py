"""LotusPro 7000 latency patch. Run as smk: check, on, report or off."""
from pathlib import Path
import sys,os,ast,fcntl,hashlib,json,re,subprocess as sp,statistics
RUNTIME=r'''
# LOTUS_FAST1
import array as _fast_array
from collections import OrderedDict as _fast_od
_fast_adapter=_base_requests.adapters.HTTPAdapter(pool_connections=4,pool_maxsize=6,max_retries=0)
_fast_audio=_fast_od()

def _fast_trim(b):
    # Narrowband mono PCM only. Never remove internal pauses or non-quiet frames.
    if not isinstance(b,bytes) or not 16000<len(b)<1600000:return b
    with _wav.open(_io.BytesIO(b),'rb') as f:
        if (f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getcomptype())!=(1,2,8000,'NONE'):return b
        raw=f.readframes(f.getnframes())
    if len(raw)%2:return b
    samples=_fast_array.array('h',raw)
    if sys_fast.byteorder!='little':samples.byteswap()
    def quiet(i):return all(-16<=x<=16 for x in samples[i:i+160])
    first,last=0,len(samples)
    while first+160<=last and quiet(first):first+=160
    while last-160>=first and quiet(last-160):last-=160
    if last-first<1600:return b
    first=max(0,first-1920);last=min(len(samples),last+2880)
    if len(samples)-(last-first)<4000:return b
    out=_io.BytesIO()
    with _wav.open(out,'wb') as f:
        f.setparams((1,2,8000,0,'NONE',''));f.writeframes(raw[2*first:2*last])
    return out.getvalue()

import sys as sys_fast
def _fast_post(url,*args,**kw):
    if not url.startswith(('https://api.openai.com/v1/','https://api.groq.com/openai/v1/')):
        return _base_requests.post(url,*args,**kw)
    if url.endswith('/audio/transcriptions'):
        try:
            item=kw['files']['file']
            if isinstance(item,(list,tuple)) and isinstance(item[1],bytes):
                b=item[1]; trimmed=_fast_trim(b)
                LOG.info('FYFAST WAV before=%.2fs sent=%.2fs',len(b)/16000,len(trimmed)/16000)
                if trimmed is not b:kw['files']=dict(kw['files'],file=(item[0],trimmed,*item[2:]))
        except Exception:LOG.info('FYFAST preserving original audio')
    # New session per request isolates headers, cookies and call data. Only TCP pools are shared.
    session=_base_requests.Session()
    session.mount('https://',_fast_adapter)
    t=_time.monotonic()
    try:
        response=session.post(url,*args,**kw)
        LOG.info('FYFAST %s status=%s elapsed=%.3fs',url.rsplit('/',1)[-1],response.status_code,_time.monotonic()-t)
        return response
    finally:
        session.adapters.pop('https://',None)
        session.close()

def _fast_price(history):
    if not history or history[-1].get('role')!='user':return
    if len(history)>1 and _re.search(r'سیم|مفتول|فیلارک|میلگرد',str(history[-2].get('content',''))) and 'رابیتس' not in history[-1].get('content',''):return
    s=_clean33(history[-1].get('content','')).strip(' .؟')
    s=_re.sub(r'^(?:سلام\s+)?(?:وقت بخیر\s+)?(?:ببخشید\s+)?','',s)
    if not _re.fullmatch(r'(?:قیمت\s+)?(?:(?:رابیتس|راویز)\s+)?(?:یک\s*هزار|هزار|1000|1[٬,]000)\s*گرم(?:ی|یه|ه)?(?:\s*(?:رو|را))?(?:\s*(?:چی|چنده|چند|چند میدین|چند می دین|چطور|چقدر میشه|قیمتش چنده|چند تومنه|می خوام|میخوام))?',s):return
    try:row=_prices33(_Path('/data/price.txt').read_text(encoding='utf-8'),1000)
    except (OSError,UnicodeError):row=None
    _note('kg',weight=1000,qty=None,verified=bool(row))
    LOG.info('FYFAST local 1000 verified=%s',bool(row))
    if row and row[0]=='13':return f'رابیتس 13 ستون 1000 گرمی، {row[1]} تومنه.'
    return 'قیمت هزار گرمی رو فعلاً نمی‌تونم تأیید کنم.'

def _fast_bytes(text,p):
    # Cache only exact, fixed-format, non-personal replies. No customer audio or STT text.
    t=str(text).strip()
    safe=bool(_re.fullmatch(r'رابیتس (?:9|13) ستون [0-9]{3,4} گرمی، [0-9]{4,9} تومنه\.',t)) or t in [x.strip() for x in _cfg.get('phrases','').splitlines() if x.strip()]
    if not safe:
        yield from _tts_bytes(text,p);return
    k=(t,p['voice'],p['speed'],_cfg.get('rev'))
    with _guard:hit=_fast_audio.get(k)
    if hit:
        LOG.info('FYFAST voice cache hit')
        _note('TTS cache')
        yield from hit;return
    frames=[]
    for frame in _tts_bytes(text,p):
        if len(frames)<601:frames.append(frame)
        yield frame
    if 0<len(frames)<=600:
        with _guard:
            _fast_audio[k]=tuple(frames)
            if len(_fast_audio)>24:_fast_audio.popitem(last=False)

_base_post=_fast_post
'''
def patch(s):
    def sub(a,b,n=1):
        nonlocal s
        if s.count(a)!=n:raise ValueError('Unexpected source near '+a[:42])
        s=s.replace(a,b)
    sub('requests=_LocalRequests()','requests=_LocalRequests()\n'+RUNTIME)
    sub('    kg33=_answer33(history)','    fast=_fast_price(history)\n    if fast is not None:return fast\n    kg33=_answer33(history)')
    sub('return _tts_bytes(text,_profile.copy())','return _fast_bytes(text,_profile.copy())')
    # Common guardrails for both text engines, including Groq fallback.
    sub("prompt=_lotus_context(raw,history)","prompt=_lotus_context(raw,history)+'\\n'+_GPT_RULES+'\\nاول جواب مستقیم بده. پاسخ در یک جمله کوتاه باشد مگر توضیح بیشتر لازم باشد.'",2)
    start=s.index("        messages[0]['content'] += '''")
    end=s.index("'''",start+len("        messages[0]['content'] += '''"))+3
    s=s[:start]+s[end:]
    compile(s,'gateway.py','exec')
    return s

def report(F):
    groups={}
    for p in sorted((F/'feed').glob('call-*.json'))[-3:]:
        try:c=json.loads(p.read_text())
        except (ValueError,OSError):continue
        print('Profile',c['rev'],*[c['profile'][k] for k in ['stt','chat','tts']])
        for e in c['events']:
            if not e.get('turn'):continue
            name=e['kind']
            if name=='packet' and e.get('total')!=None:groups.setdefault('total',[]).append(e['total'])
            if name in ['STT','LLM','ANSWER','packet']:
                print(e['turn'],name,e.get('ms'),'ms',e.get('route',''),'until packet',e.get('total',''))
            if name in ['STT','LLM','packet']:groups.setdefault(name,[]).append(e['ms'])
    for k,v in groups.items():print(k,'median ms',statistics.median(v),'count',len(v))

def run(action):
    project=Path.home()/'for/Forushyar-AI-7000'
    os.chdir(project)
    sys.path.insert(0,str(project/'LotusPanel'))
    import setup as lp
    D=lp.D; F=D/'pro-v1'; lap=D/'fast1'
    if action=='report':return report(F)
    ensure=lp.ensure
    ensure(action in ['check','on','off'] and os.getuid()!=0,'Run as smk: check/on/off/report')
    sp.run(['sudo','-v'],check=True)
    lock=(D/'lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    v=lp.inspect('voice');sip=lp.inspect('sip')
    ensure(v['State']['Running'] and sip['State']['Running'],'Phone not running')
    ensure(v['Config']['Labels'].get('com.docker.compose.project')==lp.project,'Wrong voice project')
    ensure(sip['HostConfig']['NetworkMode']!='container:'+v['Id'],'Shared network')
    lp.pinned(v)
    old=['panel.json','phone.json','pro-v1/pro.json'];new=old+['fast1/fast.json']
    target,prev=(old,new) if action=='off' else (new,old)
    path=(lap if action=='off' else F)/'gateway.py'
    mounts={m['Destination']:m['Source'] for m in v['Mounts']}
    ensure(mounts.get('/app/gateway.py')==str(path) and mounts.get('/lotus-feed')==str(F/'feed'),'Unexpected version. No change.')
    check="import hashlib;print(hashlib.sha256(open('/app/gateway.py','rb').read()).hexdigest())"
    ensure(lp.docker('exec',lp.cname('voice'),'python','-c',check)==hashlib.sha256(path.read_bytes()).hexdigest(),'Live file differs')
    original=(F/'gateway.py').read_text()
    code=original if action=='off' else patch(original)
    test="""import sys,requests,ast
s=sys.stdin.read()
compile(s,'gateway.py','exec')
print('Container compile OK')"""
    sp.run(['sudo','docker','exec','-i',lp.cname('voice'),'python','-c',test],input=code,text=True,check=True)
    if action=='check':
        print('PASS LotusPro. No service changed.');return
    if action=='on':
        ensure(not lap.is_symlink(),'Invalid path')
        lap.mkdir(exist_ok=True,mode=0o700)
        lp.write(lap/'gateway.py',code)
        lp.write(lap/'fast.json',json.dumps({'services':{'voice':{'volumes':[str(lap/'gateway.py')+':/app/gateway.py:ro']}}}))
    lp.docker(*lp.base,*sum((['-f',str(D/f)] for f in target),[]),'--profile','phone','config','--quiet')
    channels=lp.docker('exec',lp.cname('sip'),'asterisk','-rx','core show channels count')
    ensure(re.search(r'(?m)^\s*0 active channels?\s*$',channels),'Calls active or uncertain')
    try:
        lp.up(target,'voice')
        if lp.docker('exec',lp.cname('voice'),'python','-c',check)!=hashlib.sha256(code.encode()).hexdigest():raise RuntimeError('Mount mismatch')
    except BaseException:
        print('Restoring previous Voice')
        lp.up(prev,'voice');raise
    print('VOICE HEALTHY FAST',action)
if __name__=='__main__':run(sys.argv[1] if len(sys.argv)==2 else 'check')
