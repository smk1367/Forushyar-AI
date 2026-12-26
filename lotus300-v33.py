import os,sys,json,subprocess as sp,getpass,re
from pathlib import Path
KG_CODE=r'''
import re as _r33
_tr33=str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك","01234567890123456789یک")
def _clean33(t):
    t=t.translate(_tr33).replace("‌"," ").replace("ـ","").replace("ك","ک")
    t=_r33.sub(r"(?<=\d)[,٬](?=\d{3}\b)","",t)
    return " ".join(_r33.sub(r"[،,؟?!؛]"," ",t).split()).strip(". ")
_nums33={"صد":100,"یکصد":100,"یهصد":100,"دویست":200,"سیصد":300,"چهارصد":400,"پانصد":500,"پونصد":500,"ششصد":600,"هفتصد":700,"هشتصد":800,"نهصد":900,"هزار":1000,"یکهزار":1000,"یههزار":1000,"دوهزار":2000}
for _i33,_w33 in enumerate("ده بیست سی چهل پنجاه شصت هفتاد هشتاد نود".split(),1):
    _nums33[_w33]=10*_i33
    for _a33 in ["صد","یکصد"]:
        _nums33[_a33+"و"+_w33]=100+10*_i33
        _nums33[_a33+_w33]=100+10*_i33
def _forms33(n):
    return "|".join(r"\s*".join(map(_r33.escape,k)) for k in sorted(n,key=len,reverse=True))
_q33=_r33.compile(r"(?<!\w)([1-9]\d{0,5}|"+_forms33(_nums33)+r")\s*برگ(?:ی|ه)?(?!\w)")
_kg33=_r33.compile(r"(?<![\w.٫/])(?:یک|یه|1)\s*(?:کیلو|کلیو)(?:گرمی|گرم|یی|ئی|ی)?(?=\s|و|\d|صد|$)")
_ex33=_r33.compile(r"^\s*(?:و\s*)?("+_forms33(k for k,v in _nums33.items() if v<200)+r"|[1-9]\d{1,2})(?:\s*گرمی?)?(?=\s|$)")
_g33=_r33.compile(r"(?<![\w./٫])(1[0-2]\d\d)\s*گرمی?(?!\w)")
def _parse33(text):
    s=_clean33(text)
    if _r33.search(r"سیم|فیلارک|مفتول|میلگرد|کرایه|ارسال|آدرس|تخفیف|موجود|محاسبه وزن|وزن کل|اپراتور|کارشناس|انتقال|تماس|فاکتور|ثبت سفارش|فرق|مقایسه|مناسب|پیشنهاد",s): return
    if len(s)>450: return
    if not _r33.search(r"[،,]",text) and _r33.search(r"(?:1|یک|یه)\s*(?:کیلو|کلیو)\s*و?\s*(?:صد|100)\s+هزار\s*برگ",s):
        return (0,None)
    qty=list(_q33.finditer(s))
    if len(qty)>1: return
    count=None
    if qty:
        m=qty[0]; z=m[1].replace(" ","")
        count=int(z) if z.isdigit() else _nums33[z]
        s=s[:m.start()]+" "+s[m.end():]
    kg=list(_kg33.finditer(s)); grams=list(_g33.finditer(s))
    if not kg and not grams: return
    if grams and not kg and not _r33.search(r"قیمت|رابیتس|راویز|چند|چی|برگ|میخوام|می خوام",s): return
    if len(kg)+len(grams)>1: return (0,count)
    m=(kg or grams)[0]
    rest=s[m.end():]
    if kg:
        if _r33.match(r"^\s*(?:و\s*)?(?:نیم|ربع|یک چهارم|یه|یک\s+و|چند)",rest) and not rest.strip().startswith("چنده"): return (0,count)
        a=_ex33.match(rest)
        w=1000
        if a:
            z=a[1].replace(" ","")
            w+=int(z) if z.isdigit() else _nums33[z]
            rest=rest[a.end():]
    else: w=int(m[1])
    rem=s[:m.start()]+" "+rest
    rem=_r33.sub(r"(?<!\w)(?:13|سیزده)\s*ستون(?:ی)?(?!\w)"," ",rem)
    if _r33.search(r"\b(?:یا|بجای|جای|نیست|نمیخوام|نه|اشتباه|یازده|پانزده|دوازده|شانزده|هفده|هیجده|هجده|نوزده|سیزده|چهارده)\b",rem): return (0,count)
    if _r33.search(r"\d|کیلو|کلیو|صد|هزار|پنجاه|بیست|هشتاد|هفتاد|نیم|مثقال|گرم|برگ|ربع|\b(?:ده|پنج|دو|سه|چهار|شش|هفت|هشت|نه|سی|شصت|چهل|نود|ستون)\b",rem): return (0,count)
    return w,count
def _prices33(raw,w):
    rows=[]
    for line in raw.translate(_tr33).splitlines():
        s=" ".join(line.replace("٬","").replace(",","").replace("،","").split())
        m=_r33.fullmatch(r"(9|13) ستون (\d+) گرم (.+)",s)
        if m and int(m[2])==w:
            price=_r33.fullmatch(r"([1-9]\d*) تومان",m[3])
            rows.append((m[1],price[1]) if price else None)
    return rows[0] if len(rows)==1 else None
def _answer33(history):
    if not history or not isinstance(history[-1],dict) or history[-1].get("role")!="user": return
    text=history[-1].get("content")
    if not isinstance(text,str): return
    parsed=_parse33(text)
    if parsed is None: return
    w,q=parsed
    if not w:
        LOG.info("FY300 KG clarify")
        return "وزن هر برگ رو به گرم و تعداد برگ رو جدا می‌فرمایید؟"
    try: row=_prices33(Path("/data/price.txt").read_text(encoding="utf-8"),w)
    except (OSError,UnicodeError): row=None
    LOG.info("FY300 KG %s price=%s",_lotus_text(f"grams={w} sheets={q}"),"verified" if row else "unverified")
    if not row: return f"برای رابیتس {w} گرمی قیمت تأییدشده ندارم."
    if row[0]!="13": return f"قیمت سیزده ستون {w} گرمی رو باید بررسی کنیم."
    if q:
        ans=f"برای {q} برگ رابیتس {w} گرمی، قیمت هر برگ {row[1]} تومنه."
    else: ans=f"رابیتس {row[0]} ستون {w} گرمی، {row[1]} تومنه."
    if _r33.search(r"جمع|مبلغ کل|روی هم|رو هم",text): ans+=" مبلغ کل رو واحد فروش باید تأیید کنه."
    return ans

'''
if sys.argv[1:]==["demo"]:
    exec(KG_CODE)
    pricefile=Path.home()/"for/Forushyar-AI-7000/cloud-phone/data/price.txt"
    raw=pricefile.read_text(encoding="utf-8") if pricefile.is_file() else ""
    for phrase,w,q in [
        ("یک کیلو و بیست",1020,None),("یک کیلو و صد 1000 برگ می خوام قیمت چنده",1100,1000),
        ("یک کلیو وصدوپنجاه",1150,None),("یه کیلو و صدوهشتاد",1180,None),
        ("هزار برگ یک کیلو و صد",1100,1000),("۱ کیلو و ۱۰۰ گرم، ۱٬۰۰۰ برگ",1100,1000),
        ("یک کیلویی چی؟",1000,None),("یک کیلو و بیست برگ",1000,20)]:
        result=_parse33(phrase)
        if result!=(w,q): sys.exit("Failed: "+phrase)
        print(phrase, "=>",w,"g | sheets:",q,"| price:", "verified" if _prices33(raw,w) else "unverified")
    print("PASS - offline, no API calls, no service change")
    sys.exit()
if len(sys.argv) not in (2,3) or sys.argv[1] not in ("check","baseline","stt","both","off") or (len(sys.argv)==3 and sys.argv[2]!="--text"):
    sys.exit("lotus300-v33.py check|baseline|stt|both|off [--text]")
if not __debug__: sys.exit("Run without -O")
os.chdir(Path.home()/"for/Forushyar-AI-7000")
os.umask(0o077)
d=Path.home()/".lotus-gpt300"
v="forushyar-cloud-7000-voice-1"
def run(*args):
    return sp.check_output(["sudo","docker",*args],text=True).strip()
base=["compose","-p","forushyar-cloud-7000","--env-file",".env","-f","compose.cloud.yml","-f",".secrets/phone-compose.json"]
up=["--profile","phone","up","-d","--no-deps","--no-build","--pull","never","--wait","--wait-timeout","150","voice"]
def idle():
    s=run("exec","forushyar-cloud-7000-sip-1","asterisk","-rx","core show channels count")
    if not re.search(r"(?m)^\s*0 active channels?\s*$",s):
        sys.exit("SIP busy or unknown. Stop.")
def restore():
    run(*base,*up)
    (d/"key").unlink(missing_ok=True)
    print("Original voice restored")
d.mkdir(mode=0o700,exist_ok=True)
if d.is_symlink() or d.stat().st_uid!=os.getuid(): sys.exit("Unsafe directory")
d.chmod(0o700)
import fcntl
lock=(d/"lock").open("a")
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
if sys.argv[1]!="check": idle()
if sys.argv[1]!="off":
    if run("exec",v,"printenv","LLM_PROVIDER")!="groq": sys.exit("Expected original Groq. Run off first.")
if sys.argv[1]=="off":
    if not (d/"key").is_file(): sys.exit("No test key found")
    restore()
    sys.exit()
uid=run("exec",v,"id","-u")
gid=run("exec",v,"id","-g")
if uid!="65534" or gid!="65534": sys.exit("Unexpected voice identity")
image=run("inspect","-f","{{.Image}}",v)
def grant(path):
    sp.run(["sudo","chgrp","--no-dereference","65534",str(path)],check=True)
    path.chmod(0o640)
if (d/"key").exists(): sys.exit("Run off first")
src=Path("cloud-phone/gateway.py").read_text()
mark="    if os.environ.get('LLM_PROVIDER', 'groq') == 'openrouter':"
assert src.count(mark)==1 and "def _lotus_cloud_answer(history):" in src
patch="""    if os.getenv('LLM_PROVIDER') == 'openai':
        messages[0]['content'] += '''
پاسخ تلفنی کوتاه و محاوره‌ای بده. واحد رابیتس برگ است. رول نگو.
وزن و تعداد مشخص را دوباره نپرس. وزن سفارش را تغییر نده.
قیمت، مبلغ، موجودی یا ثبت سفارش را اعلام نکن. محاسبه نکن.
اگر فقط وزن یا تعداد نامشخص است همان یک مورد را بپرس.'''
        t=time.monotonic()
        try:
            data=api_json('https://api.openai.com/v1/chat/completions',
                Path('/run/lotus-key').read_text().strip(),
                json=dict(model='gpt-5.4-nano',messages=messages,
                          reasoning_effort='none',max_completion_tokens=180,store=False))
            c=data['choices'][0]
            text=(c['message']['content'] or '').strip()
            if c['finish_reason']!='stop' or not text:
                raise ValueError('incomplete')
        except Exception as e:
            LOG.warning('LOTUS GPT failed: %s',type(e).__name__)
            raise
        LOG.info('FY300 GPT OK %s %.2fs usage=%s',data.get('model'),time.monotonic()-t,data.get('usage',{}))
        return text
"""
import ast,time
mode=sys.argv[1]
config={"LOTUS_TEST_TEXT_UNTIL":str(int(time.time()+900) if "--text" in sys.argv else 0)}
if mode=="both": config["LLM_PROVIDER"]="openai"
tree=ast.parse(src)
def require(ok,msg):
    if not ok: sys.exit("STOP: "+msg)
url="https://api.groq.com/openai/v1/audio/transcriptions"
calls=[x for x in ast.walk(tree) if isinstance(x,ast.Call) and x.args and getattr(x.args[0],"value",None)==url]
require(len(calls)==1,"Unknown STT implementation. Show gateway.py lines 66-119 with secrets removed.")
call=calls[0]
fn=ast.get_source_segment(src,call.func)
require(fn in ("api_json","requests.post") and any(x.arg=="files" for x in call.keywords),"Unsupported STT call "+fn)
if mode!="baseline":
    lines=src.splitlines(True)
    pos=call.lineno-1
    b=lines[pos].encode()
    lines[pos]=(b[:call.col_offset]+b"_lotus_request"+b[call.func.end_col_offset:]).decode()
    src="".join(lines)
helper=KG_CODE+r'''
import functools as _ft, inspect as _ins
_lotus_start=0
_lotus_say=0
_lotus_cloud=False
import re as _rx32
def _fy32_follow(history,raw):
    if not isinstance(history,list) or len(history)<2: return
    prev,last=history[-2:]
    if not isinstance(prev,dict) or not isinstance(last,dict): return
    if prev.get("role")!="assistant" or last.get("role")!="user": return
    def clean(s):
        return " ".join(str(s).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك","01234567890123456789یک")).replace("\u200c"," ").split()).strip(" ؟?،,.!")
    p=clean(prev.get("content",""))
    if not _rx32.fullmatch(r"رابیتس (?:9|13) ستون [0-9]{3,4} گرمی[،, ]+[0-9٬,]+ (?:تومن|تومان)(?:ه| است)?",p): return
    q=clean(last.get("content",""))
    m=_rx32.fullmatch(r"(?:رابیتس )?(.+?)(?: گرم(?:ی)?)? (?:چی|چطور|چنده|چطور میشه)",q)
    if not m: return
    n=m[1].strip()
    tens="بیست سی چهل پنجاه شصت هفتاد هشتاد نود".split()
    words={"هزار":1000,"یک هزار":1000,"یک کیلو":1000}
    for i,w in enumerate("صد دویست سیصد چهارصد پانصد ششصد هفتصد هشتصد نهصد هزار".split(),1):
        words[w]=100*i
        for j,z in enumerate(tens,2): words[w+" و "+z]=i*100+j*10
    words["هزار و صد"]=1100
    words["هزار و یکصد"]=1100
    for j,z in enumerate(tens,2): words["هزار و صد و "+z]=1100+10*j
    weight=int(n) if _rx32.fullmatch(r"[1-9][0-9]{2,3}",n) else words.get(n)
    if not weight: return
    # Never forward an unverified price or a substitute weight to the caller.
    try:
        result=_lotus_local([{"role":"user","content":f"قیمت رابیتس {weight} گرمی چنده"}],raw)
        if isinstance(result,str) and _rx32.fullmatch(r"رابیتس (?:9|13) ستون "+str(weight)+r" گرمی[،, ]+[0-9٬,]+ (?:تومن|تومان)(?:ه| است)?",clean(result)):
            LOG.info("FY300 FOLLOWUP local_verified")
            return result
    except Exception as exc:
        LOG.warning("FY300 FOLLOWUP error=%s",type(exc).__name__)
    LOG.info("FY300 FOLLOWUP unverified")
    return "قیمت این وزن رو نتونستم از فهرست تأیید کنم."

def _lotus_text(s):
    if time.time()<int(os.getenv("LOTUS_TEST_TEXT_UNTIL","0")):
        return str(s).replace("\n"," ").replace("\r"," ")[:220]
    return "[private]"
def _lotus_request(url,*args,**kw):
    t=time.monotonic()
    try:
        r=requests.post("https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization":"Bearer "+Path("/run/lotus-key").read_text().strip()},
            files=kw["files"],data={"model":"gpt-transcribe",
            "prompt":"مکالمه تلفنی فروش رابیتس لوتوس به فارسی ایران. رابیتس، راویز، ستون، تعداد برگ، وزن هر برگ به گرم یا کیلو، سیم فیلارک. عبارت‌های محاوره‌ای وزن و تعداد برگ را عیناً بنویس."},
            timeout=(3,8),allow_redirects=False)
        r.raise_for_status()
        obj=r.json()
        if not isinstance(obj.get("text"),str): raise ValueError("missing text")
        LOG.info("FY300 RAW_CHARS=%d",len(obj["text"].strip()))
        LOG.info("FY300 STT_API=OpenAI seconds=%.3f usage=%s",time.monotonic()-t,obj.get("usage",{}))
        return obj if _DICT else r
    except Exception as exc:
        LOG.warning("FY300 STT_FALLBACK=Groq error=%s status=%s",type(exc).__name__,getattr(getattr(exc,"response",None),"status_code","-"))
        for item in kw["files"].values():
            stream=item[1] if isinstance(item,(tuple,list)) else item
            if hasattr(stream,"seek"): stream.seek(0)
        return _ORIGINAL(url,*args,**kw)
def _lotus_timer(name):
    def decorate(func):
        def before(*a,**kw):
            global _lotus_start,_lotus_say,_lotus_cloud
            t=time.monotonic()
            if name=="STT": _lotus_start=t; _lotus_say=0
            if name=="ANSWER":
                _lotus_cloud=False
                history=a[0] if a else kw.get("history")
                if isinstance(history,list) and history and isinstance(history[-1],dict):
                    LOG.info("FY300 INPUT %s",_lotus_text(history[-1].get("content","")))
            if name=="LLM": _lotus_cloud=True
            if name=="SPEAK": _lotus_say=t
            return t
        def after(t,value):
            if name=="SPEAK":
                global _lotus_say
                _lotus_say=0
                return
            label=("cloud" if _lotus_cloud else "local/clarify") if name=="ANSWER" else ""
            LOG.info("FY300 %s %.3fs %s %s",name,time.monotonic()-t,label,_lotus_text(value) if name!="LLM" else "")
        @_ft.wraps(func)
        def sync(*a,**kw):
            t=before(*a,**kw)
            val=func(*a,**kw)
            after(t,val)
            return val
        @_ft.wraps(func)
        async def async_fn(*a,**kw):
            t=before(*a,**kw)
            val=await func(*a,**kw)
            after(t,val)
            return val
        return async_fn if _ins.iscoroutinefunction(func) else sync
    return decorate
def _lotus_packet(func):
    @_ft.wraps(func)
    def wrapped(*a,**kw):
        global _lotus_say,_lotus_start
        result=func(*a,**kw)
        if _lotus_say and isinstance(result,(bytes,bytearray)) and result[:1]==b"\x10":
            t=time.monotonic()
            LOG.info("FY300 first_packet=%.3fs STT_to_packet=%s",t-_lotus_say,("%.3fs"%(t-_lotus_start)) if _lotus_start else "NA")
            _lotus_say=_lotus_start=0
        return result
    return wrapped
'''.replace("_DICT",str(fn=="api_json")).replace("_ORIGINAL",fn)
# Instrument the final definitions, including the outer transcription wrapper.
functions=[n for n in ast.parse(src).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
nodes={n.name:n for n in functions}
owners=[n for n in functions if n.name=="transcribe" and n.lineno<=call.lineno<=n.end_lineno]
require(len(owners)==1,"Unknown STT owner")
nodes["transcribe"]=owners[0]
print("STT probe: transcribe at line",owners[0].lineno)
lines=src.splitlines(True)
for name,label in {"transcribe":"STT","answer":"ANSWER","_lotus_cloud_answer":"LLM","speak":"SPEAK","packet":"PACKET"}.items():
    require(name in nodes and not nodes[name].decorator_list,"Unexpected function: "+name)
    i=nodes[name].lineno-1
    lines[i]=("@_lotus_packet" if name=="packet" else "@_lotus_timer("+repr(label)+")")+"\n"+lines[i]
# Insert before the earliest plain module function, after imports.
i=min(n.lineno for n in ast.parse(src).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and not n.decorator_list)-1
lines.insert(i,helper+"\n")
src="".join(lines)
if mode=="both": src=src.replace(mark,patch+mark)

anchor="    local=_lotus_local(history,raw)"
require(src.count(anchor)==1,"Local price handler changed")
if mode!="baseline":
    src=src.replace(anchor,"    follow32=_fy32_follow(history,raw)\n    if follow32 is not None: return follow32\n"+anchor)
if mode!="baseline":
    anchor33="def answer(history):"
    require(src.count(anchor33)==1,"Unexpected answer function")
    src=src.replace(anchor33,anchor33+"\n    kg33=_answer33(history)\n    if kg33 is not None: return kg33")
compile(src,"gateway.py","exec")
g=d/"gateway.py"
k=d/"key"
f=d/"override.json"
for file in [g,f]:
    file.unlink(missing_ok=True)
g.write_text(src)
grant(g)
vol=[str(g)+":/app/gateway.py:ro",str(k)+":/run/lotus-key:ro"]
f.write_text(json.dumps({"services":{"voice":{"environment":config,"volumes":vol}}}))
cmd=base+["-f",str(f)]
probe="""import os
assert os.getuid()==65534
s=open('/app/gateway.py').read()
compile(s,'gateway.py','exec')
assert 'FY300 first_packet' in s and open('/run/lotus-key').read().startswith('sk-')
"""
import hashlib
probe+="import hashlib\nassert hashlib.sha256(s.encode()).hexdigest()=="+repr(hashlib.sha256(src.encode()).hexdigest())+"\n"
def check():
    run("run","--rm","--network","none","--read-only","--cap-drop","ALL",
        "--user",uid+":"+gid,"--entrypoint","python","-v",vol[0],"-v",vol[1],image,"-c",probe)
def diagnostics():
    report=[]
    for args in [("logs","--tail","60",v),("inspect","-f","{{json .State.Health}}",v)]:
        try:
            r=sp.run(["sudo","docker",*args],capture_output=True,text=True,timeout=8)
            report.append(r.stdout+r.stderr)
        except Exception: report.append("Diagnostic unavailable")
    raw="\n".join(report).replace(key,"[redacted]")
    raw=re.sub(r"(?i)(sk-|gsk_|bearer +)[a-z0-9_.-]+","[redacted]",raw)
    p=d/"failed.log"
    p.write_text(raw)
    print("Private diagnostic:",p)
with k.open("x") as h: h.write("sk-dummy")
try:
    grant(k)
    run(*cmd,"--profile","phone","config","--quiet")
    check()
    print("PASS: voice UID 65534 can read code and dummy key. Syntax OK.")
finally: k.unlink(missing_ok=True)
if sys.argv[1]=="check": sys.exit()
if mode!="baseline": print("Test calls send caller speech to OpenAI. Use test calls only.")
if "--text" in sys.argv: print("Test transcripts and replies will be written to Docker logs for up to 15 minutes.")
key="sk-dummy" if mode=="baseline" else getpass.getpass("OpenAI API KEY: ").strip()
if not key.startswith("sk-"): sys.exit("Invalid key format")
with k.open("x") as h: h.write(key)
try:
    grant(k)
    check()
    idle()
except BaseException:
    k.unlink(missing_ok=True)
    raise
try:
    run(*cmd,*up)
    run("exec",v,"python","-c",probe+"assert os.getenv('LLM_PROVIDER')=="+repr("openai" if mode=="both" else "groq"))
except BaseException:
    print("Activation failed. Saving diagnostics and restoring...")
    try: diagnostics()
    finally: restore()
    raise
print("VOICE HEALTHY",mode,"- call 300 and verify FY300 logs")
