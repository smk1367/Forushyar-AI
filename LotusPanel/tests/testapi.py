from pathlib import Path
import sys,types,tempfile,os,json,asyncio,subprocess,logging,time
from fastapi import FastAPI,HTTPException,Request
from fastapi.testclient import TestClient
from types import SimpleNamespace as Obj
from unittest.mock import patch
sys.path.insert(0,'LotusPanel')
def user(request:Request):return Obj(role=request.headers.get('role','ADMIN'),id=1)
def csrf(request:Request):
 if request.headers.get('X-CSRF-Token')!='good':raise HTTPException(403)
sys.modules['app.api.auth']=Obj(current_employee=user)
sys.modules['app.security']=Obj(require_csrf=csrf)
import engines as e
app=FastAPI();app.include_router(e.router)
c=TestClient(app);tmp=tempfile.TemporaryDirectory()
e.ROOT=Path(tmp.name);e.KEY=e.ROOT/'key'
url='/api/v1/phone-engines'
h={'X-CSRF-Token':'good'}
assert c.get(url,headers={'role':'SALES'}).status_code==403
data=c.get(url).json(); print(data)
body=dict(rev=0,profile=dict(data['profile'],stt='openai'),accept=True)
assert c.post(url,json=body).status_code==403
assert c.post(url,json=body,headers=h).status_code==409
e.KEY.write_text('sk-test')
assert c.post(url,json=body,headers=h).status_code==200
assert c.post(url,json=body,headers=h).status_code==409
assert c.post(url,json={**body,'profile':{'stt':'xxx'}},headers=h).status_code==422
os.environ['GROQ_API_KEY']='test'
async def fake(self,url,**kwargs):
 return Obj(status_code=200,json=lambda:dict(text='ok',choices=[dict(message=dict(content='fine'))]),content=b'RIFF123')
with patch('httpx.AsyncClient.post',fake):
 for setting in ['groq','openai']:
    for k in ['chat','stt','tts']:
        cfg=e.Profile(**{k:'edge' if setting=='groq' and k=='tts' else setting})
        r=c.post(url+'/test/'+k,headers={**h,'X-Profile':cfg.model_dump_json(),'X-Ext':'wav','X-Billing':'yes'},content=b'dummy')
        assert r.status_code==200,r.text
print('API PASS')
