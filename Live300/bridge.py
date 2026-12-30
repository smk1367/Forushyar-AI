"""One AudioSocket call, no local recording or transcript logging."""
import asyncio
import base64
import json
import os
import struct
import sys
import time
from contextlib import suppress

from lotus_live.commerce import CATALOG, Commerce
from lotus_live.voice import Dispatcher, config, connect, headers


def ulaw(x):
    sign = 128 if x < 0 else 0
    v = min(32635,abs(x)) + 132
    exponent = v.bit_length()-8
    return 255 ^ (sign | exponent<<4 | (v>>(exponent+3))&15)


def linear(b):
    b ^= 255
    v = ((132 + ((b & 15)<<3)) << ((b >> 4)&7)) - 132
    return -v if b & 128 else v


DECODE = [struct.pack('<h',linear(i)) for i in range(256)]
URL = 'wss://api.openai.com/v1/live/sessions'


async def uplink(reader,ws):
    buf = bytearray()
    while True:
        kind,n = struct.unpack('!BH',await reader.readexactly(3))
        data = await reader.readexactly(n)
        if kind in (0,255):
            return
        if kind == 3:
            continue
        if kind != 16 or n%2:
            raise ValueError('bad frame')
        buf.extend(ulaw(v) for v, in struct.iter_unpack('<h',data))
        while len(buf)>=160:
            await ws.send(json.dumps(dict(type='session.input_audio.append',
                                          audio=base64.b64encode(buf[:160]).decode())))
            del buf[:160]


async def play(writer,buf):
    deadline = time.monotonic()
    while True:
        if len(buf)<160:
            await asyncio.sleep(.005)
            deadline = max(deadline,time.monotonic())
            continue
        frame = b''.join(DECODE[b] for b in buf[:160])
        del buf[:160]
        writer.write(b'\x10\x01\x40'+frame)
        await writer.drain()
        deadline = max(deadline+.020,time.monotonic())
        await asyncio.sleep(max(0,deadline-time.monotonic()))


async def receive(ws,buf,events):
    first=True
    async for raw in ws:
        e=json.loads(raw)
        kind=e['type']
        if kind=='session.output_audio.delta':
            if first:
                print('FIRST AUDIO')
                first=False
            buf.extend(base64.b64decode(e['delta']))
            if len(buf)>8000:
                del buf[:-4000]
        elif kind=='session.closed':
            return
        elif kind=='error':
            print('LIVE ERROR',str(e.get('error',{}).get('code','unknown'))[:80])
            return
        elif kind=='response.event':
            events.put_nowait(e)


async def tools(events,ws,commerce):
    d=Dispatcher(commerce)
    while True:
        await d.handle(await events.get(),ws.send)


def start_event():
    session=config(phone=True)
    session.pop('type',None)
    session['audio']['format']=dict(type='audio/pcmu',rate=8000)
    session['instructions']+=' این تماس آزمایشی است. انتقال و پرونده شخصی فعال نیستند.'
    return json.dumps(dict(type='session.start',session=session))


async def live(reader,writer,commerce):
    async with connect(URL,additional_headers=headers(),open_timeout=9,close_timeout=2) as ws:
        await ws.send(start_event())
        async with asyncio.timeout(12):
            while True:
                e=json.loads(await ws.recv())
                if e['type']=='session.started':
                    print('GPT-LIVE READY')
                    break
                if e['type'] in ('error','session.closed'):
                    print('START FAILED',str(e.get('error',{}).get('code','unknown'))[:80])
                    return
        buf=bytearray()
        events=asyncio.Queue(256)
        jobs=[asyncio.create_task(c) for c in (uplink(reader,ws),receive(ws,buf,events),
                                               play(writer,buf),tools(events,ws,commerce))]
        try:
            done,_=await asyncio.wait(jobs,return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in jobs:
                task.cancel()
            await asyncio.gather(*jobs,return_exceptions=True)
            with suppress(Exception):
                await ws.send('{"type":"session.close"}')


async def run():
    from redis.asyncio import Redis
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    import httpx
    settings=json.loads(sys.stdin.readline())
    os.environ['OPENAI_API_KEY']=settings['key']
    db=create_async_engine(settings['db'])
    cache=Redis.from_url(settings['redis'])
    async def query(params):
        async with db.connect() as conn:
            return (await conn.execute(text(CATALOG),params)).mappings().all()
    async with asyncio.timeout(25):
        await cache.ping()
        await query(dict(wire=False,sku='__LIVE300_CHECK__',pattern='^$'))
        async with httpx.AsyncClient(timeout=10) as client:
            for model in ('gpt-live-1.2','gpt-6-luna'):
                r=await client.get('https://api.openai.com/v1/models/'+model,headers=headers())
                if r.status_code!=200:
                    print('MODEL CHECK FAILED',model,r.status_code)
                    return
    used=False
    finished=asyncio.Event()
    async def call(reader,writer):
        nonlocal used
        mine=False
        try:
            head=await asyncio.wait_for(reader.readexactly(19),4)
            if not os.path.isfile("/tmp/armed") or used or head[:3]!=b'\1\0\x10':
                return
            used=mine=True
            print('CALL 300')
            async with asyncio.timeout(180):
                await live(reader,writer,Commerce(cache,query,'phone'))
        except asyncio.IncompleteReadError:
            pass
        except Exception as exc:
            print('CALL ERROR',type(exc).__name__,getattr(getattr(exc,'response',None),'status_code',''))
        finally:
            writer.close()
            if mine:
                finished.set()
    async with await asyncio.start_server(call,'0.0.0.0',9073):
        print('BRIDGE READY')
        for _ in range(150):
            if used or finished.is_set():
                break
            await asyncio.sleep(1)
        if used:
            await finished.wait()
    await cache.aclose()
    await db.dispose()
    print('CALL ENDED' if used else 'NO CALL')


if __name__=='__main__':
    try:
        asyncio.run(run())
    except Exception as exc:
        print('BRIDGE FAILED',type(exc).__name__)
        sys.exit(1)
