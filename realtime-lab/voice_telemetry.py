"""Per-call telemetry, durable retry queue and ephemeral dashboard heartbeat."""
import asyncio, contextvars, json, os, time, uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import httpx
from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name(".env"))

TURN = contextvars.ContextVar('voice_turn', default=None)
SESSION = contextvars.ContextVar('voice_session', default=None)
SPOOL = Path(__file__).resolve().parent / 'analytics-spool'
ACTIVE = {}
LAST = None
MODEL = os.getenv('LOTUS_LLM_MODEL','qwen/qwen3.8-27b')

def now(): return datetime.now(timezone.utc).isoformat()
def elapsed(start): return round(time.monotonic()-start, 3)
def endpoint(path):
    u=urlsplit(os.environ['LOTUS_CONFIG_URL'])
    return urlunsplit((u.scheme,u.netloc,path,'',''))
def headers(): return {'X-API-Key':os.environ['LOTUS_CONFIG_API_KEY']}
def session_start():
    s={'id':str(uuid.uuid4()),'started_at':now(),'turns':[],'quota':{}}
    ACTIVE[s['id']]={'id':s['id'],'started_at':s['started_at'],'phase':'greeting'}
    return s

def phase(value):
    s=SESSION.get()
    if s and s['id'] in ACTIVE: ACTIVE[s['id']]['phase']=value

def revision(value):
    s=SESSION.get()
    if s and s['id'] in ACTIVE: ACTIVE[s['id']]['revision']=value

def record_llm(response, model, seconds):
    t=TURN.get(); s=SESSION.get()
    if t is None: return
    t.update(llm_model=model,provider='groq')
    t['llm_seconds']=round((t.get('llm_seconds') or 0)+seconds,3)
    if response.is_success:
        try:
            data=response.json(); usage=data.get('usage') or {}
            for k in ('prompt_tokens','completion_tokens','total_tokens'):
                v=usage.get(k)
                if isinstance(v,int) and not isinstance(v,bool) and v>=0: t[k]=min(1000000,t.get(k,0)+v)
        except (ValueError,TypeError): pass
    if s is not None:
        q={k:str(response.headers[k])[:80] for k in ('x-ratelimit-limit-requests','x-ratelimit-remaining-requests','x-ratelimit-limit-tokens','x-ratelimit-remaining-tokens','x-ratelimit-reset-requests','x-ratelimit-reset-tokens') if k in response.headers}
        if q: s['quota']={'observed_at':now(),**q}

def finish(s,start,reason):
    global LAST
    ACTIVE.pop(s['id'],None)
    s.update(ended_at=now(),duration_seconds=min(3600,elapsed(start)),end_reason=reason)
    s['turns']=s['turns'][:100]
    SPOOL.mkdir(mode=0o700,exist_ok=True)
    f=SPOOL/(s['id']+'.json'); tmp=f.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8') as w:
        os.fchmod(w.fileno(),0o600); json.dump(s,w,ensure_ascii=False); w.flush(); os.fsync(w.fileno())
    tmp.replace(f)
    LAST=s['id']
    print('AI ANALYTICS QUEUED',s['id'],flush=True)

async def publish_once(client):
    for f in sorted(SPOOL.glob('*.json'))[:20]:
        try:
            data=json.loads(f.read_text(encoding='utf-8'))
            r=await client.post(endpoint('/api/v1/ai-analytics/completed'),headers=headers(),json=data,timeout=6)
            r.raise_for_status()
            if r.json().get('status') not in ('recorded','already_recorded'): raise ValueError('unconfirmed storage')
            f.unlink(); print('AI ANALYTICS STORED',data['id'],flush=True)
        except Exception as e:
            print('AI ANALYTICS RETRY',type(e).__name__,getattr(getattr(e,'response',None),'status_code',''),flush=True)
            # Keep payload on disk, retry later; no transcript or credentials in logs.
            break

async def delivery_loop():
    async with httpx.AsyncClient() as client:
        while True:
            await publish_once(client)
            await asyncio.sleep(3)

async def heartbeat_loop():
    async with httpx.AsyncClient() as client:
        failed=False
        while True:
            try:
                r=await client.post(endpoint('/api/v1/voice-runtime/heartbeat'),headers=headers(),json={'model':MODEL,'active':list(ACTIVE.values())[:10],'last_finished':LAST,'pending':sum(1 for _ in SPOOL.glob('*.json'))},timeout=3)
                r.raise_for_status()
                if failed: print('VOICE HEARTBEAT RESTORED',flush=True)
                failed=False
            except Exception as e:
                if not failed: print('VOICE HEARTBEAT UNAVAILABLE',type(e).__name__,flush=True)
                failed=True
            await asyncio.sleep(3)
