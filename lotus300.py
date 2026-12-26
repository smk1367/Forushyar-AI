import os,sys,json,subprocess as sp,getpass,re
from pathlib import Path
if sys.argv[1:] not in (["on"],["off"]): sys.exit("Usage: python3 lotus300.py on|off")
os.chdir(Path.home()/"for/Forushyar-AI-7000")
os.umask(0o077)
d=Path.home()/".lotus-gpt300"
v="forushyar-cloud-7000-voice-1"
def run(*args):
    return sp.check_output(["sudo","docker",*args],text=True).strip()
base=["compose","-p","forushyar-cloud-7000","--env-file",".env","-f","compose.cloud.yml","-f",".secrets/phone-compose.json"]
up=["--profile","phone","up","-d","--no-deps","--no-build","--pull","never","--wait","--wait-timeout","90","voice"]
def idle():
    s=run("exec","forushyar-cloud-7000-sip-1","asterisk","-rx","core show channels count")
    if not re.search(r"(?m)^\s*0 active channels?\s*$",s):
        sys.exit("SIP busy or unknown. Stop.")
def restore():
    run(*base,*up)
    (d/"key").unlink(missing_ok=True)
    print("Original voice restored")
idle()
if sys.argv[1]=="off":
    if not (d/"key").is_file(): sys.exit("No test key found")
    restore()
    sys.exit()
d.mkdir(mode=0o700,exist_ok=True)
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
        LOG.info('LOTUS GPT OK %s %.2fs',data.get('model'),time.monotonic()-t)
        return text
"""
src=src.replace(mark,patch+mark)
compile(src,"gateway.py","exec")
(d/"gateway.py").write_text(src)
f=d/"override.json"
f.write_text(json.dumps({"services":{"voice":{"environment":{"LLM_PROVIDER":"openai"},
    "volumes":[str(d/"gateway.py")+":/app/gateway.py:ro",str(d/"key")+":/run/lotus-key:ro"]}}}))
cmd=base+["-f",str(f)]
run(*cmd,"--profile","phone","config","--quiet")
key=getpass.getpass("OpenAI API KEY: ").strip()
if not key.startswith("sk-"): sys.exit("Invalid key format")
idle()
with (d/"key").open("x") as h: h.write(key)
try:
    run(*cmd,*up)
    run("exec",v,"python","-c","import os; assert os.getenv('LLM_PROVIDER')=='openai' and open('/run/lotus-key').read().strip() and 'LOTUS GPT OK' in open('/app/gateway.py').read()")
except BaseException:
    print("Activation failed. Restoring...")
    restore()
    raise
print("Voice healthy. Call 300 now.")
