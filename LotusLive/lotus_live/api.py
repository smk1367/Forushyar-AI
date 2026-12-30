import asyncio
import json
import logging
from starlette.concurrency import run_in_threadpool
import os
import re
from contextlib import suppress
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from openai import OpenAI
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.auth import current_employee
from app.db.session import SessionLocal
from app.models.customer import Customer
from app.security import require_csrf
from .commerce import CATALOG, Commerce
from .voice import Dispatcher, attach, config, path, post

router = APIRouter(prefix="/lotus-live")
tasks = set()
log = logging.getLogger("lotus.live")


def cache():
    from app.main import redis_client
    if redis_client is None:
        raise HTTPException(503)
    return redis_client


async def staff(employee=Depends(current_employee)):
    if employee.role not in {"ADMIN","MANAGER","SALES"}:
        raise HTTPException(403)
    return employee


async def query(params):
    async with SessionLocal() as db:
        return (await db.execute(text(CATALOG),params)).mappings().all()


async def serve(ws,sid,commerce,phone):
    handler = Dispatcher(commerce)
    closed = False
    try:
        async with asyncio.timeout(1800):
            async for raw in ws:
                event = json.loads(raw)
                if event["type"] == "session.closed":
                    closed = True
                    break
                await handler.handle(event,ws.send)
    except Exception as exc:
        log.warning("Sideband stopped %s",type(exc).__name__)
    finally:
        if not closed:
            with suppress(Exception):
                await ws.send('{"type":"session.close"}')
            if phone and not commerce.sent:
                with suppress(Exception):
                    await post(path(sid)+"/hangup")
        await ws.close()


async def begin(sid,owner,customer=None,phone=False,target=""):
    async def transfer():
        await post(path(sid)+"/refer",{"target_uri":target})
    commerce = Commerce(cache(),query,owner,transfer if phone and target else None,customer)
    ws = await attach(sid)
    task = asyncio.create_task(serve(ws,sid,commerce,phone))
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def shutdown():
    active = list(tasks)
    for task in active:
        task.cancel()
    await asyncio.gather(*active,return_exceptions=True)


class Offer(BaseModel):
    sdp: str = Field(min_length=30,max_length=65536)
    customer_id: UUID | None = None


@router.get("",include_in_schema=False)
async def page(employee=Depends(staff)):
    return FileResponse(Path(__file__).with_name("index.html"),headers={"Cache-Control":"no-store"})


@router.post("/connect",dependencies=[Depends(require_csrf)])
async def web(offer:Offer,employee=Depends(staff)):
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(503)
    if not offer.sdp.startswith("v=0") or "m=audio " not in offer.sdp or "m=video " in offer.sdp:
        raise HTTPException(400)
    owner = str(employee.id)
    throttle = "lotus:start:"+owner
    if not await cache().set(throttle,"1",nx=True,ex=8):
        raise HTTPException(429)
    customer = None
    if offer.customer_id:
        if employee.role not in {"ADMIN","MANAGER"}:
            raise HTTPException(403)
        async with SessionLocal() as db:
            row = await db.get(Customer,offer.customer_id)
            if row is None:
                raise HTTPException(404)
            customer = dict(id=str(row.id),name=row.full_name)
    try:
        reply = await post("",dict(session=config(customer=bool(customer)),
                                   transport=dict(type="webrtc",sdp=offer.sdp)))
        await begin(reply["session"]["id"],owner,customer)
        return {"sdp":reply["transport"]["sdp"]}
    except Exception as exc:
        log.warning("WebRTC start failed %s",type(exc).__name__)
        raise HTTPException(502,"Live unavailable") from None


@router.get("/draft/{code}")
async def draft(code:str,employee=Depends(staff)):
    if not re.fullmatch("[0-9]{8}",code):
        raise HTTPException(404)
    raw = await cache().get("lotus:draft:"+code)
    if not raw:
        raise HTTPException(404)
    data = json.loads(raw)
    if employee.role not in {"ADMIN","MANAGER"} and data["owner"] != str(employee.id):
        raise HTTPException(404)
    return data


def verified(raw,headers,secret):
    with OpenAI(webhook_secret=secret) as client:
        client.webhooks.verify_signature(raw,headers)
    return json.loads(raw)


@router.post("/sip")
async def sip(request:Request):
    secret = os.getenv("LOTUS_WEBHOOK_SECRET")
    allowed = os.getenv("LOTUS_SIP_TO")
    if os.getenv("LOTUS_SIP")!="1" or not secret or not allowed or not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(404)
    raw = await request.body()
    if len(raw)>65536:
        raise HTTPException(413)
    try:
        event = await run_in_threadpool(verified,raw,request.headers,secret)
    except Exception:
        raise HTTPException(401) from None
    data = event.get("data",{})
    if event.get("type")!="live.transport.incoming" or data.get("type")!="sip":
        return {"ignored":True}
    sid = data["session_id"]
    prefix = path(sid)
    to = [h["value"] for h in data.get("sip_headers",[]) if h["name"].lower()=="to"]
    if to != [allowed]:
        return {"ignored":True}
    target = os.getenv("LOTUS_OPERATOR","")
    if target and not re.fullmatch(r"(?:sip:[A-Za-z0-9+_.-]+@[A-Za-z0-9.-]+(?::[0-9]+)?|tel:[+][0-9]+)",target):
        raise HTTPException(503)
    lock = "lotus:sip:"+sid
    if not await cache().set(lock,"pending",nx=True,ex=86400):
        return {"duplicate":True}
    try:
        await post(prefix+"/accept",{"session":config(True,False,target)})
    except Exception:
        await cache().delete(lock)
        raise HTTPException(502) from None
    try:
        await begin(sid,"phone",phone=True,target=target)
    except Exception:
        with suppress(Exception):
            await post(prefix+"/hangup")
        raise HTTPException(502) from None
    return {"accepted":True}
