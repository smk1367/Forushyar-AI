import asyncio
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock
from fastapi import APIRouter,Depends,HTTPException,FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel,Field
import httpx
import bridge,economy,install
from lotus_live.commerce import selector


class Trio(unittest.IsolatedAsyncioTestCase):
    def test_modes(self):
        for mode,kind in [('gpt','responses'),('hybrid','client')]:
            self.assertEqual(json.loads(bridge.start_event(mode))['session']['delegation']['type'],kind)

    def test_gate(self):
        g=economy.Gate()
        frames=[g.feed(struct.pack('<h',1300)*160,True) for _ in range(10)]
        self.assertEqual(frames[4][0],'interrupt')
        for _ in range(21):
            action,raw=g.feed(bytes(320),False)
        self.assertEqual(action,'turn')
        self.assertEqual(len(raw),31*320)

    def test_selector(self):
        self.assertEqual(selector('رابیتس ۱۳ ستون ۸۸۰ گرمی'),selector(880))
        with self.assertRaises(ValueError):
            selector('۸۸۰ یا ۹۷۰')

    async def test_groq(self):
        replies=[dict(tool_calls=[dict(id='abc',type='function',function=dict(name='lookup',
                      arguments='{"product":"880","quantity":500}'))]),dict(content='قیمت از فروش‌یار دریافت شد')]
        def provider(req):
            self.assertEqual(req.url.host,'api.groq.com')
            if len(replies)==1:
                self.assertEqual(json.loads(req.content)['messages'][-1]['role'],'tool')
            return httpx.Response(200,json={'choices':[dict(message=replies.pop(0))]})
        commerce=AsyncMock()
        commerce.execute.return_value=dict(status='ok')
        with patch.dict(os.environ,GROQ_API_KEY='mock'):
            async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
                await economy.answer(client,[dict(role='user',content='قیمت')],commerce)
        commerce.execute.assert_awaited_once_with('lookup',dict(product='880',quantity=500))

    async def test_interrupt_stops_playback(self):
        reader=asyncio.StreamReader()
        writer=AsyncMock()
        sent=[]
        writer.write=sent.append
        with patch.object(economy,'synth',AsyncMock(return_value=bytes(320*200))):
            job=asyncio.create_task(economy.economy(reader,writer,None))
            for _ in range(100):
                if sent:break
                await asyncio.sleep(.01)
            self.assertTrue(sent)
            reader.feed_data((bytes([16,1,64])+struct.pack('<h',1500)*160)*6)
            await asyncio.sleep(.03)
            count=len(sent)
            await asyncio.sleep(.06)
            self.assertEqual(count,len(sent))
            reader.feed_data(bytes(3))
            await asyncio.wait_for(job,1)

    async def test_hybrid(self):
        h=economy.Hybrid()
        for word in ('هشتصد',' و هشتاد'):
            h.feed(dict(type='session.input_transcript.delta',delta=word))
        for _ in range(2):
            h.feed(dict(type='session.delegation.created',delegation=dict(id='item_a',target='client')))
        self.assertEqual(h.pending.qsize(),1)
        ws=AsyncMock()
        with patch.object(economy,'answer',AsyncMock(return_value='پاسخ')) as answer:
            t=asyncio.create_task(h.serve(ws,None))
            for _ in range(100):
                if ws.send.called:break
                await asyncio.sleep(.01)
            t.cancel()
            await asyncio.gather(t,return_exceptions=True)
            self.assertEqual(answer.await_args.args[1][-1]['content'],'هشتصد و هشتاد')
            self.assertEqual(json.loads(ws.send.await_args.args[0])['delegation_id'],'item_a')

    def test_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            a=Path(td)/'a'
            a.write_bytes(b'old')
            with patch.object(install,'restart',side_effect=[RuntimeError(),None]):
                with self.assertRaises(RuntimeError):
                    install.update([a],[b'new'],[b'old'],True)
            self.assertEqual(a.read_bytes(),b'old')

    def test_dashboard_to_call(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,OPENAI_API_KEY='test',GROQ_API_KEY='test'):
            router=APIRouter()
            def admin():return True
            def csrf():return True
            config=dict(globals(),router=router,admin=admin,require_csrf=csrf)
            exec((install.HERE/'routes.inc').read_text(),config)
            f=Path(td)/'trio300.json'
            config.update(_tri_dir=Path(td),_tri_file=f)
            app=FastAPI()
            app.include_router(router)
            client=TestClient(app)
            for rev,mode in enumerate(('groq','hybrid','gpt')):
                self.assertEqual(client.post('/trio300',json=dict(rev=rev,mode=mode)).status_code,200)
                self.assertEqual(bridge.mode_now(f),mode)
            self.assertEqual(client.post('/trio300',json=dict(rev=0,mode='groq')).status_code,409)
            self.assertEqual(client.post('/trio300',json=dict(rev=3,mode='unknown')).status_code,422)
            os.environ['GROQ_API_KEY']=''
            self.assertEqual(client.post('/trio300',json=dict(rev=3,mode='hybrid')).status_code,409)
            self.assertEqual(bridge.mode_now(f),'gpt')
