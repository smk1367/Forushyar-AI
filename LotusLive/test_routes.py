"""Offline endpoint contract tests. Replace database, auth and provider boundaries."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient


async def staff():
    return SimpleNamespace(id="1",role="SALES")


def csrf():
    pass


deps = {"app.api.auth":SimpleNamespace(current_employee=staff),
        "app.security":SimpleNamespace(require_csrf=csrf),
        "app.db.session":SimpleNamespace(SessionLocal=MagicMock()),
        "app.models.customer":SimpleNamespace(Customer=MagicMock()),
        "sqlalchemy":SimpleNamespace(text=str),"openai":SimpleNamespace(OpenAI=MagicMock())}
with patch.dict(sys.modules,deps):
    from lotus_live import api

app = FastAPI()
app.include_router(api.router)
client = TestClient(app)


class Endpoints(unittest.TestCase):
    def setUp(self):
        cache = MagicMock()
        cache.set = AsyncMock(side_effect=[True,False])
        cache.get = AsyncMock(return_value='{"owner":"2"}')
        env = dict(OPENAI_API_KEY="test",LOTUS_SIP="1",LOTUS_WEBHOOK_SECRET="test",
                   LOTUS_SIP_TO="sip:test",LOTUS_OPERATOR="")
        self.enterContext(patch.dict(os.environ,env))
        self.enterContext(patch.object(api,"cache",return_value=cache))
        self.post = self.enterContext(patch.object(api,"post",new_callable=AsyncMock))
        self.begin = self.enterContext(patch.object(api,"begin",new_callable=AsyncMock))

    def test_sdp(self):
        self.post.return_value = {"session":{"id":"live_1"},"transport":{"sdp":"answer"}}
        offer = {"sdp":"v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"}
        r = client.post("/lotus-live/connect",json=offer)
        self.assertEqual(r.json(),{"sdp":"answer"})
        self.begin.assert_awaited_once_with("live_1","1",None)
        self.assertEqual(client.post("/lotus-live/connect",json=offer).status_code,429)

    def test_scope(self):
        self.assertEqual(client.get("/lotus-live/draft/12345678").status_code,404)

    def test_sip_signature_failure(self):
        with patch.object(api,"verified",side_effect=ValueError()):
            self.assertEqual(client.post("/lotus-live/sip").status_code,401)
        self.post.assert_not_awaited()

    def test_webhook(self):
        event = {"type":"live.transport.incoming","data":{"type":"sip","session_id":"live_1",
                 "sip_headers":[{"name":"To","value":"sip:test"}]}}
        with patch.object(api,"verified",return_value=event):
            self.assertEqual(client.post("/lotus-live/sip").json(),{"accepted":True})
            self.assertEqual(client.post("/lotus-live/sip").json(),{"duplicate":True})
        self.post.assert_awaited_once()
        self.begin.assert_awaited_once()

    def test_cleanup(self):
        import asyncio
        ws = MagicMock()
        ws.__aiter__.return_value = []
        ws.close = AsyncMock()
        ws.send = AsyncMock()
        asyncio.run(api.serve(ws,"live_1",SimpleNamespace(sent=False),True))
        self.post.assert_awaited_once_with("/live_1/hangup")
        ws.close.assert_awaited_once()


if __name__=="__main__":
    unittest.main()
