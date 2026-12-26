# Appended to engines.py
from fastapi import Response
import re
from pydantic import field_validator
FEED=Path('/lotus-feed')
class Studio(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    rev:int=Field(ge=0,default=0)
    knowledge:str=Field(default='',max_length=30000)
    tone:Literal['default','formal','warm','sales','brief']='default'
    glossary:str=Field(default='',max_length=1500)
    rms:int=Field(default=0,ge=0,le=3000)
    end:int=Field(default=0,ge=0,le=2000)
    delay:int=Field(default=1200,ge=500,le=5000)
    phrases:str=Field(default='',max_length=500)
    rates:dict[str,float]=Field(default_factory=dict)
    @field_validator('glossary')
    @classmethod
    def rules(cls,v):
        for line in v.splitlines():
            if not line.strip():continue
            pair=line.split('=')
            if len(pair)!=2 or not all(re.fullmatch(r'[آ-ی‌ ءئؤ]{1,45}',x.strip()) and x.strip() for x in pair):
                raise ValueError('glossary')
        return v
    @field_validator('phrases')
    @classmethod
    def short(cls,v):
        if len(v.splitlines())>6 or any(len(s)>55 or re.search(r'\d|تومان|ریال',s) for s in v.splitlines()):raise ValueError('phrases')
        return v
    @field_validator('rates')
    @classmethod
    def valid_rates(cls,v):
        if not all(k in ('oi','oo','oc','gi','go','os','gs','ot') and 0<=n<=100000 for k,n in v.items()):raise ValueError('rates')
        return v
    @field_validator('rms')
    @classmethod
    def threshold(cls,v):
        if 0<v<50:raise ValueError('rms')
        return v
    @field_validator('end')
    @classmethod
    def silence(cls,v):
        if 0<v<300:raise ValueError('end')
        return v

def _readj(file,default):
    try:
        if file.is_symlink() or file.stat().st_size>2000000:return default
        return json.loads(file.read_text())
    except (OSError,ValueError):return default
def _put(file,data):
    with tempfile.NamedTemporaryFile('w',dir=ROOT,delete=False) as f:
        json.dump(data,f,ensure_ascii=False)
        f.flush()
        os.fchmod(f.fileno(),0o644)
        os.fsync(f.fileno())
    os.replace(f.name,file)
def _cfg():
    return Studio.model_validate(_readj(ROOT/'studio.json',{})).model_dump()
def _until():return _readj(ROOT/'capture.json',{}).get('until',0)
@router.get('/pro/info')
def info(response:Response,employee=Depends(admin)):
    response.headers['Cache-Control']='no-store'
    return dict(config=_cfg(),source=_readj(FEED/'source.json',{}),until=_until())
@router.post('/pro/config',dependencies=[Depends(require_csrf)])
def config(body:Studio,employee=Depends(admin)):
    with (ROOT/'lock').open('a') as l:
        fcntl.flock(l,fcntl.LOCK_EX)
        old=_cfg()
        if old['rev']!=body.rev:raise HTTPException(409,'نسخه تغییر کرده، بازخوانی کنید.')
        if body.end and not _readj(FEED/'source.json',{}).get('vad'): raise HTTPException(409,'تنظیم پایان گفتار پشتیبانی نشد')
        if body.phrases.strip() and not _readj(FEED/'source.json',{}).get('wait'):raise HTTPException(409,'مسیر پخش سازگار نیست')
        if body.rev:_put(ROOT/'studio.previous.json',old)
        result=dict(body.model_dump(),rev=body.rev+1)
        _put(ROOT/'studio.json',result)
        return result
@router.post('/pro/privacy/{mode}',dependencies=[Depends(require_csrf)])
def capture(mode:Literal['on','off'],employee=Depends(admin)):
    now=time.time()
    _put(ROOT/'capture.json',dict(start=now,until=now+900 if mode=='on' else 0))
    return dict(until=_until())
@router.get('/pro/live')
def live(response:Response,employee=Depends(admin)):
    response.headers['Cache-Control']='no-store'
    end=_until()
    out=[]
    for path in sorted(FEED.glob('call-*.json'),reverse=True)[:60]:
        data=_readj(path,None)
        if not data:continue
        if time.time()<end:
            secret=_readj(path.with_suffix('.private'),{})
            if secret.get('until')==end:data['texts']=secret.get('texts',{})
        out.append(data)
    return dict(calls=out,until=end)
