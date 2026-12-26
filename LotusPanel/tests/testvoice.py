import tempfile,sys,subprocess,asyncio,logging,os,time,io,json,itertools
from pathlib import Path
src="""import os,asyncio,time,logging
from pathlib import Path
HELLO='سلام'
CACHE={}
LOG=logging.getLogger()
def api_json(url,key,**kw):
    if 'chat/completions' in url:return {'choices':[{'finish_reason':'stop','message':{'content':'gpt'}}]}
    return {'text':'groq'}
def transcribe(audio):
    return api_json(
        'https://api.groq.com/openai/v1/audio/transcriptions',
        'groq',files={'file':('a.wav',audio)},data={})['text']
def answer(history):
    raw="prices"
    local=_lotus_local(history,raw)
    return _lotus_cloud_answer(history)
def _lotus_local(history,raw):return None
def _lotus_cloud_answer(history):
    messages=[{'role':'system','content':'test'}]+history
    if os.environ.get('LLM_PROVIDER', 'groq') == 'openrouter':
        return 'or'
    return 'groq'
def packet():return bytes([16])
async def speak():return packet()
def _lotus_live_pcm(text):
    yield b'edge'
async def call():
    return _profile.copy()
"""
class R:
 fail=False
 def post(self,url,**kw):
    assert kw['headers']['Authorization']=='Bearer sk-test'
    if self.fail: raise ValueError()
    return self
 def raise_for_status(self):pass
 def __enter__(self):return self
 def __exit__(self,*a):pass
 def json(self):return {'text':'oa'}
 def iter_content(self,n):yield b'1'*959;yield b'2'*961
 status_code=200
 headers={}
req=R()
with tempfile.TemporaryDirectory() as d:
 p=Path(d)
 (p/'key').write_text('sk-test')
 for is_async in [True,False]:
    (p/'src.py').write_text(src.replace('def _lotus_live_pcm','async def _lotus_live_pcm') if is_async else src)
    subprocess.run([sys.executable,'LotusPanel/build_voice.py',p/'src.py',p/'out.py'],check=True)
    ns={'requests':req}
    exec((p/'out.py').read_text().replace('/lotus-secret/key',str(p/'key')),ns)
    ns['_settings_path']=p/'settings'
    for stt,chat,tts in itertools.product(['groq','openai'],['groq','openai'],['edge','openai']):
        prof=dict(ns['_standard'],stt=stt,chat=chat,tts=tts)
        (p/'settings').write_text(json.dumps(dict(profile=prof,rev=5)))
        assert asyncio.run(ns['call']())==prof
        assert ns['transcribe'](b'a')==('groq' if stt=='groq' else 'oa')
        assert ns['answer']([])==('groq' if chat=='groq' else 'gpt')
        async def audio():
            it=ns['_lotus_live_pcm']('test')
            return [b async for b in it] if is_async else list(it)
        pcm=asyncio.run(audio())
        assert pcm==[b'edge'] if tts=='edge' else list(map(len,pcm))==[320,320]
    ns['_profile']['fallback']=True
    req.fail=True
    assert ns['transcribe'](b'a')=='groq'
    assert asyncio.run(audio())==[b'edge']
    req.fail=False
print('16 combinations PASS')
