import json as _j,uuid as _uuid,os as _os,time as _time,tempfile as _tmp,contextvars as _cv,threading as _thread,io as _io,wave as _wav,re as _re
from pathlib import Path as _Path
_feed=_Path('/lotus-feed')
_state=_Path('/lotus-profile')
_current=_cv.ContextVar('lotus_call',default=None)
_cfg={}
_guard=_thread.RLock()
def _read(file):
    try:return _j.loads(file.read_text())
    except Exception:return {}
def _write(file,data):
    with _tmp.NamedTemporaryFile('w',dir=_feed,delete=False) as t:
        _j.dump(data,t,ensure_ascii=False)
        t.flush()
        _os.fchmod(t.fileno(),0o644)
    _os.replace(t.name,file)
def _tone():
    return {'formal':'لحن رسمی و محترمانه داشته باش.','warm':'صمیمی و محترمانه حرف بزن.','brief':'فقط یک جمله کوتاه و مستقیم بگو.','sales':'مثل کارشناس فروش، اول جواب مستقیم بده و فقط اگر لازم است یک سؤال کوتاه بپرس.'}.get(_cfg.get('tone'),'')
def _knowledge(raw):
    return _cfg.get('knowledge','').strip() or raw
def _words(text):
    for pair in _cfg.get('glossary','').splitlines():
        if '=' in pair:
            a,b=map(str.strip,pair.split('=',1))
            text=_re.sub(r'(?<!\w)'+_re.escape(a)+r'(?!\w)',lambda m:b,text)
    return text
def _snapshot():
    try:
        raw=_Path('/data/prompt.txt').read_text()
        price=_Path('/data/price.txt').read_text()
        rows,wire=_lotus_parse_prices(price)
        base=raw.split('[LOTUS_KNOWLEDGE_V1]',1)[-1].split('[END_LOTUS_KNOWLEDGE_V1]',1)[0].strip()
        _write(_feed/'source.json',dict(base=base,raw=raw,price=price,rows=rows,wire=wire,
            effective=_lotus_context(raw,[])+_GPT_RULES,wait=_WAIT_OK,vad=_VAD_OK,stamp=_time.time(),rev=_cfg.get('rev',0),rms=RMS))
    except Exception as e:LOG.warning('Studio snapshot %s',type(e).__name__)
def _private_cleanup():
    while True:
        try:
            end=_read(_state/'capture.json').get('until',0)
            for p in _feed.glob('call-*.private'):
                if end<=_time.time() or _read(p).get('until')!=end:p.unlink(missing_ok=True)
        except Exception:pass
        _time.sleep(3)
def _note(kind,txt=None,**kw):
    c=_current.get()
    if not c:return
    try:
        with _guard:
            if c['done']:return
            now=_time.time()
            e=dict(kind=kind,t=now,turn=c['turn'],**kw)
            c['events'].append(e)
            c['events']=c['events'][-400:]
            if kind=='end':c['done']=True
            p=_feed/('call-'+c['id']+'.json')
            _write(p,c)
            if isinstance(txt,str) and txt:
                end=_read(_state/'capture.json').get('until',0)
                if now<end:
                    f=p.with_suffix('.private')
                    old=_read(f)
                    texts=old.get('texts',{}) if old.get('until')==end else {}
                    texts[str(now)]=txt[:450]
                    _write(f,dict(until=end,texts=dict(list(texts.items())[-150:])))
    except Exception:LOG.warning('Studio event unavailable')
def _begin(selected,rev):
    global _cfg,RMS
    prev=_cfg
    _cfg=_read(_state/'studio.json')
    if prev.get('rev')!=_cfg.get('rev'):CACHE.clear()
    RMS=_cfg.get('rms') or _original_rms
    now=_time.time()
    token=_current.set(dict(id=str(int(now*1000))+'-'+_uuid.uuid4().hex[:6],start=now,profile=selected,rev=rev,studio=_cfg.get('rev',0),rates=_cfg.get('rates',{}),events=[],turn=0,done=False))
    _snapshot()
    _note('start')
    try:
        for p in sorted(_feed.glob('call-*.json'),reverse=True)[60:]:p.unlink(missing_ok=True)
    except OSError:pass
    return token
async def _waiting(job,say):
    lines=[s.strip() for s in _cfg.get('phrases','').splitlines() if s.strip()]
    if not lines:return await job
    task=asyncio.ensure_future(job)
    try:
        done,_=await asyncio.wait([task],timeout=_cfg.get('delay',1200)/1000)
        c=_current.get()
        if not done and c and not task.done() and not c.get('waited'):
            c['waited']=True
            _note('wait')
            await say(lines[int(c['start'])%len(lines)])
        return await task
    finally:
        if not task.done():task.cancel()
def _post(url,*args,**kw):
    c=_current.get()
    if not c:return _base_post(url,*args,**kw)
    engine='openai' if url.startswith('https://api.openai.com/') else 'groq' if url.startswith('https://api.groq.com/') else ''
    stage={'transcriptions':'stt','completions':'chat','speech':'tts'}.get(url.rsplit('/',1)[-1])
    if not engine or not stage:return _base_post(url,*args,**kw)
    t=_time.monotonic()
    try:r=_base_post(url,*args,**kw)
    except Exception:
        _note('failure',engine=engine,stage=stage)
        raise
    metrics={}
    try:
        if r.ok:
            if stage=='tts':metrics['chars']=len(kw['json']['input'])
            else:
                data=r.json()
                usage=data.get('usage') or {}
                if stage=='chat':
                    metrics.update(inp=usage.get('prompt_tokens'),out=usage.get('completion_tokens'),cached=(usage.get('prompt_tokens_details') or {}).get('cached_tokens',0))
                else:
                    sec=usage.get('seconds') or data.get('duration')
                    if not sec:
                        audio=kw['files']['file'][1]
                        with _wav.open(_io.BytesIO(audio),'rb') as f:sec=f.getnframes()/f.getframerate()
                        metrics['estimate']=True
                    metrics['seconds']=round(sec,3)
    except Exception:pass
    _note('request' if r.ok else 'failure',engine=engine,stage=stage,status=r.status_code,ms=round((_time.monotonic()-t)*1000),**metrics)
    return r
class _LocalRequests:
    def __getattr__(self,name):return getattr(_base_requests,name)
    post=staticmethod(_post)
