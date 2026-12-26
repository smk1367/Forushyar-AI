"""Admin-only phone profiles and isolated, explicitly triggered provider tests."""
import os,json,time,fcntl,base64,tempfile,asyncio
from pathlib import Path
from typing import Literal
import httpx
from pydantic import BaseModel,ConfigDict,Field
from fastapi import APIRouter,Depends,HTTPException,Request
from app.api.auth import current_employee
from app.security import require_csrf

ROOT=Path("/lotus-profile")
KEY=Path("/lotus-secret/key")
router=APIRouter(prefix="/api/v1/phone-engines")
class Profile(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    stt:Literal["groq","openai"]="groq"
    chat:Literal["groq","openai"]="groq"
    tts:Literal["edge","openai"]="edge"
    voice:Literal["coral","nova","shimmer","alloy"]="coral"
    speed:float=Field(default=1.0,ge=0.85,le=1.2,allow_inf_nan=False)
    fallback:bool=False
class Update(BaseModel):
    model_config=ConfigDict(extra="forbid")
    rev:int=Field(ge=0)
    profile:Profile
    accept:bool=False
def admin(employee=Depends(current_employee)):
    if employee.role!="ADMIN": raise HTTPException(403,"فقط مدیر سیستم")
    return employee
def secret():
    return KEY.read_text().strip() if KEY.is_file() else ""
def read():
    p=ROOT/"settings.json"
    if not p.exists():return dict(rev=0,profile=Profile().model_dump(),history=[])
    data=json.loads(p.read_text())
    Profile.model_validate(data["profile"])
    return data
@router.get("")
def get_config(employee=Depends(admin)):
    return dict(**read(),adapter=os.getenv("PANEL300_READY")=="1",openai=bool(secret()),groq=bool(os.getenv("GROQ_API_KEY")))
@router.post("",dependencies=[Depends(require_csrf)])
def save(body:Update,employee=Depends(admin)):
    cfg=body.profile.model_dump()
    if "openai" in cfg.values():
        if not secret(): raise HTTPException(409,"کلید OpenAI روی سرور تنظیم نشده است.")
        if not body.accept: raise HTTPException(400,"تأیید مصرف اعتبار لازم است.")
    with (ROOT/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        data=read()
        if body.rev!=data["rev"]:raise HTTPException(409,"تنظیمات تغییر کرده است. دوباره بارگذاری کنید.")
        old={k:data[k] for k in ("rev","profile")}
        old["time"]=int(time.time())
        data=dict(rev=body.rev+1,profile=cfg,history=[old]+data["history"][:9],by=str(employee.id))
        with tempfile.NamedTemporaryFile(dir=ROOT,mode="w",delete=False) as tmp:
            json.dump(data,tmp)
            tmp.flush()
            os.fchmod(tmp.fileno(),0o644)
            os.fsync(tmp.fileno())
        os.replace(tmp.name,ROOT/"settings.json")
    return get_config(employee)

limit=asyncio.Semaphore(2)
@router.post("/test/{stage}",dependencies=[Depends(require_csrf)])
async def test(stage:Literal["stt","chat","tts"],request:Request,employee=Depends(admin)):
    try:
        cfg=Profile.model_validate_json(request.headers["x-profile"])
    except Exception: raise HTTPException(422,"تنظیمات نامعتبر است")
    provider=getattr(cfg,stage)
    key=secret() if provider=="openai" else os.getenv("GROQ_API_KEY")
    if provider!="edge" and not key:raise HTTPException(409,"کلید سرویس تنظیم نشده است")
    if provider=="openai" and request.headers.get("x-billing")!="yes":raise HTTPException(400,"مصرف تأیید نشد")
    buf=bytearray()
    async for chunk in request.stream():
        if len(buf)+len(chunk)>3*1024*1024:raise HTTPException(413,"حداکثر حجم ۳ مگابایت است")
        buf.extend(chunk)
    if not buf:raise HTTPException(400,"نمونه خالی است")
    url="https://api.openai.com/v1/" if provider=="openai" else "https://api.groq.com/openai/v1/"
    headers={"Authorization":"Bearer "+key} if provider!="edge" else {}
    if stage=="stt":
        ext=request.headers.get("x-ext","")
        if ext not in ("wav","mp3","webm","m4a","ogg","flac"):raise HTTPException(400,"نوع فایل پشتیبانی نمی‌شود")
        url+="audio/transcriptions"
        form={"model":"gpt-transcribe","prompt":"مکالمه تلفنی فروش رابیتس لوتوس به فارسی ایران. رابیتس، راویز، ستون، تعداد برگ، وزن هر برگ به گرم یا کیلو، سیم فیلارک. عبارت‌های محاوره‌ای وزن و تعداد برگ را عیناً بنویس."}
        if provider=="groq": form.update(model="whisper-large-v3",language="fa",temperature="0")
        opts=dict(data=form,files={"file":("test."+ext,bytes(buf))})
    else:
        text=buf.decode(errors="replace").strip()
        if not 0<len(text)<=350:raise HTTPException(400,"متن باید بین ۱ تا ۳۵۰ نویسه باشد")
        if stage=="chat":
            url+="chat/completions"
            opts=dict(json=dict(model="gpt-5.4-nano" if provider=="openai" else "openai/gpt-oss-20b",
                messages=[dict(role="system",content="دستیار تلفنی رابیتس لوتوس هستی. پاسخ کوتاه فارسی بده. وزن و تعداد را جدا کن. قیمت، آدرس و موجودی نساز. این تست بدون دسترسی به فهرست فروش است."),dict(role="user",content=text)],
                max_completion_tokens=256 if provider=="openai" else 2048,reasoning_effort="none" if provider=="openai" else "medium"))
            if provider=="openai":opts["json"]["store"]=False
        elif provider=="edge":
            url="http://speech:8001/v1/audio/speech"
            opts=dict(json={"text":text})
        else:
            url+="audio/speech"
            opts=dict(json=dict(model="gpt-4o-mini-tts",input=text,voice=cfg.voice,speed=cfg.speed,response_format="wav",instructions="با لحن طبیعی و محترمانه به فارسی ایران صحبت کن."))
    if limit.locked():raise HTTPException(429,"تست دیگری در حال اجراست")
    async with limit:
        try:
            async with httpx.AsyncClient(timeout=35,trust_env=False) as client:
                start=time.monotonic()
                resp=await client.post(url,headers=headers,**opts)
                ms=round((time.monotonic()-start)*1000)
            if resp.status_code!=200:raise HTTPException(502,f"پاسخ سرویس {provider} با کد {resp.status_code}")
            result=dict(ms=ms,provider=provider)
            if stage=="tts":
                if not resp.content.startswith(b"RIFF"):raise ValueError()
                result["audio"]=base64.b64encode(resp.content).decode()
            else:
                obj=resp.json()
                result["text"]=obj["text"] if stage=="stt" else obj["choices"][0]["message"]["content"]
                if not result["text"]:raise ValueError()
            return result
        except (httpx.HTTPError,ValueError,TypeError,KeyError,IndexError):raise HTTPException(502,"سرویس در دسترس نیست یا خروجی معتبر نداد")
