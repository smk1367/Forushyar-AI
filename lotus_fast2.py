"""Update for an active LotusPro Fast1. Run as smk."""
from pathlib import Path
import sys,os,ast,fcntl,hashlib,json,re,subprocess as sp,statistics
def patch(s):
    def sub(a,b):
        nonlocal s
        if s.count(a)!=1:raise ValueError('Unexpected gateway near '+a[:45])
        s=s.replace(a,b)
    sub('# LOTUS_FAST1','# LOTUS_FAST2')
    sub('if (f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getcomptype())!=(1,2,8000,\'NONE\'):return b',"""rate=f.getframerate()
        if rate not in (8000,16000) or (f.getnchannels(),f.getsampwidth(),f.getcomptype())!=(1,2,'NONE'):return b""")
    a=s.index('    def quiet(i):',s.index('def _fast_trim('))
    b=s.index('    out=_io.BytesIO()',a)
    s=s[:a]+'''    frame=rate//50
    def quiet(i):return all(-16<=x<=16 for x in samples[i:i+frame])
    first,last=0,len(samples)
    while first+frame<=last and quiet(first):first+=frame
    while last-frame>=first and quiet(last-frame):last-=frame
    LOG.info('FY2 edges rate=%d quiet_start=%.2f quiet_end=%.2f',rate,first/rate,(len(samples)-last)/rate)
    if last-first<rate//5:return b
    first=max(0,first-12*frame);last=min(len(samples),last+18*frame)
    if len(samples)-(last-first)<rate//2:return b
'''+s[b:]
    sub("f.setparams((1,2,8000,0,'NONE',''));f.writeframes(raw[2*first:2*last])","f.setparams((1,2,rate,0,'NONE',''));f.writeframes(raw[2*first:2*last])")
    sub("LOG.info('FYFAST WAV before=%.2fs sent=%.2fs',len(b)/16000,len(trimmed)/16000)", """with _wav.open(_io.BytesIO(b),'rb') as src,_wav.open(_io.BytesIO(trimmed),'rb') as dst:
                    LOG.info('FY2 WAV rate=%d channels=%d before=%.3fs sent=%.3fs',src.getframerate(),src.getnchannels(),src.getnframes()/src.getframerate(),dst.getnframes()/dst.getframerate())""")
    sub('با لحن طبیعی و محترمانه به فارسی ایران صحبت کن.','مثل یک کارشناس فروش خوش‌برخورد و پرانرژی، با فارسی محاوره‌ای ایران و لبخند ملایم در صدا صحبت کن. شروع جمله سرزنده باشد. ریتم روان و مکث‌ها کوتاه باشند. وزن، تعداد و قیمت را واضح و شمرده بگو. متن را دقیق بخوان، چیزی اضافه نکن. از لحن یکنواخت یا نمایشی دوری کن.')
    sub("    task=asyncio.ensure_future(job)","    task=asyncio.ensure_future(job)")
    sub("            await say(lines[int(c['start'])%len(lines)])","""            c['filler_active']=True
            try:await say(lines[int(c['start'])%len(lines)])
            finally:c['filler_active']=False""")
    sub('            _note("packet",ms=', '''            ctx=_current.get()
            if ctx and ctx.get("filler_active"):
                LOG.info("FY2 WAIT_PACKET start_to_wait=%.3fs",t-_lotus_start if _lotus_start else -1)
                _note("wait_packet",ms=round((t-_lotus_say)*1000))
                _lotus_say=0
                return result
            if _lotus_start:
                LOG.info("FY2 RESPONSE_PACKET STT_to_audio=%.3fs",t-_lotus_start)
            _note("packet",ms=''')
    sub("    _note('start')","""    _note('start')
    LOG.info('FY2 loaded voice=%s speed=%s wait_lines=%s delay_ms=%s RMS=%s end_ms_setting=%s',selected.get('voice') if selected['tts']=='openai' else 'edge',selected.get('speed') if selected['tts']=='openai' else '-',len(_cfg.get('phrases','').splitlines()),_cfg.get('delay'),RMS,_cfg.get('end'))""")
    sub("            if stage=='tts':metrics['chars']=len(kw['json']['input'])","""            if stage=='tts':metrics['chars']=len(kw['json']['input'])""")
    sub("                usage=data.get('usage') or {}", """                usage=data.get('usage') or {}
                if stage=='chat':
                    choice=(data.get('choices') or [{}])[0]
                    LOG.info('FY2 chat=%s finish=%s tokens=%s chars=%d',engine,choice.get('finish_reason'),usage.get('completion_tokens'),len((choice.get('message') or {}).get('content') or ''))""")
    compile(s,'gateway.py','exec')
    return s

def vad_info(s):
    print('VAD summary (no recordings)')
    for f in ast.walk(ast.parse(s)):
        if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef)) and f.name in ('put_nowait','_finish','next_audio','_reset_capture','_lotus_live_make_vad'):
            print(f.name)
            for x in ast.walk(f):
                if isinstance(x,(ast.If,ast.While,ast.Compare,ast.Assign,ast.AugAssign)):
                    v=ast.unparse(x.test if isinstance(x,(ast.If,ast.While)) else x)
                    if re.search('rms|silent|vad|quiet|silence|threshold|end|frames|noise|tail|speech|capture|limit|energy|timeout|len\\(',v,re.I) and not re.search('secret|key|token|password|authorization|https?://',v,re.I):
                        print(x.lineno,v[:180])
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
    D=lp.D; F=D/'pro-v1'; lap=D/'fast2'; source=D/'fast1'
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
    old=['panel.json','phone.json','pro-v1/pro.json','fast1/fast.json'];new=old[:-1]+['fast2/fast.json']
    target,prev=(old,new) if action=='off' else (new,old)
    path=(lap if action=='off' else source)/'gateway.py'
    mounts={m['Destination']:m['Source'] for m in v['Mounts']}
    ensure(mounts.get('/app/gateway.py')==str(path) and mounts.get('/lotus-feed')==str(F/'feed'),'Unexpected version. No change.')
    check="import hashlib;print(hashlib.sha256(open('/app/gateway.py','rb').read()).hexdigest())"
    ensure(lp.docker('exec',lp.cname('voice'),'python','-c',check)==hashlib.sha256(path.read_bytes()).hexdigest(),'Live file differs')
    original=(source/'gateway.py').read_text()
    code=original if action=='off' else patch(original)
    test="""import sys,requests,ast
s=sys.stdin.read()
compile(s,'gateway.py','exec')
print('Container compile OK')"""
    sp.run(['sudo','docker','exec','-i',lp.cname('voice'),'python','-c',test],input=code,text=True,check=True)
    if action=='check':
        vad_info(original);print('PASS Fast2. No service changed.');return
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
    print('VOICE HEALTHY FAST2',action)
if __name__=='__main__':run(sys.argv[1] if len(sys.argv)==2 else 'check')
