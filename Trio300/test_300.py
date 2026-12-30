import asyncio
import base64
import json
import struct
import unittest
from unittest.mock import AsyncMock,MagicMock

from run import route
from bridge import ulaw,linear,play,uplink,start_event,receive


class Tests(unittest.IsolatedAsyncioTestCase):
    def test_route(self):
        d="  '300' => 1. Answer()\n    2. AudioSocket(foo,127.0.0.1:9073)"
        self.assertTrue(route(d))
        self.assertFalse(route(d.replace('300','302')))
        self.assertFalse(route(d+'\n'+d.replace('300','302')))
        self.assertFalse(route(d.replace('9073','9074')))

    def test_codec(self):
        for x in range(-32768,32768):
            self.assertLessEqual(abs(linear(ulaw(x))-x),645)

    def test_event(self):
        s=json.loads(start_event())['session']
        self.assertEqual(s['audio']['format'],{'type':'audio/pcmu','rate':8000})
        self.assertEqual([x['name'] for x in s['delegation']['responses']['tools']],['lookup','draft'])

    async def test_send(self):
        reader=asyncio.StreamReader()
        reader.feed_data((b'\x10\x00\xa0'+bytes(160))*2+bytes(3))
        ws=AsyncMock()
        await uplink(reader,ws)
        self.assertEqual(base64.b64decode(json.loads(ws.send.await_args.args[0])['audio']),b'\xff'*160)

    async def test_play(self):
        writer=MagicMock()
        writer.drain=AsyncMock()
        buf=bytearray()
        ws=MagicMock()
        ws.__aiter__.return_value=[json.dumps({'type':'session.output_audio.delta','delta':base64.b64encode(b'\xff'*160).decode()})]
        await receive(ws,buf,asyncio.Queue())
        t=asyncio.create_task(play(writer,buf))
        await asyncio.sleep(.01)
        t.cancel()
        await asyncio.gather(t,return_exceptions=True)
        writer.write.assert_called_once_with(b'\x10\x01\x40'+bytes(320))
