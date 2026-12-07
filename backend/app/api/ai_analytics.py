from datetime import datetime, timedelta, timezone, time
from pathlib import Path
from uuid import UUID
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, AwareDatetime
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.auth import current_employee
from app.api.deps import require_api_key
from app.db.session import get_db
from app.models.conversation import Conversation, ConversationMessage
from app.models.employee import Employee
import json, os

router=APIRouter(tags=['AI call analytics'])
IRAN=timezone(timedelta(hours=3,minutes=30))
class Turn(BaseModel):
    user:str=Field(default='',max_length=2000)
    assistant:str=Field(default='',max_length=12000)
    played:bool=False
    audio_seconds:float=Field(default=0,ge=0,le=600)
    stt_seconds:float|None=Field(default=None,ge=0,le=600)
    llm_seconds:float|None=Field(default=None,ge=0,le=600)
    tts_seconds:float|None=Field(default=None,ge=0,le=600)
    stt_model:str=Field(default='',max_length=120)
    stt_success:bool=False
    llm_model:str=Field(default='',max_length=120)
    provider:str=Field(default='',max_length=30)
    prompt_tokens:int|None=Field(default=None,ge=0,le=1000000)
    completion_tokens:int|None=Field(default=None,ge=0,le=1000000)
    total_tokens:int|None=Field(default=None,ge=0,le=1000000)
    error:str=Field(default='',max_length=32)
class Session(BaseModel):
    id:UUID
    started_at:AwareDatetime
    ended_at:AwareDatetime
    duration_seconds:float=Field(ge=0,le=3600)
    end_reason:Literal['disconnected','idle','goodbye','error']
    turns:list[Turn]=Field(max_length=100)
    quota:dict[str,str]=Field(default_factory=dict,max_length=10)

def analytics_reader(e:Employee=Depends(current_employee)):
    if e.role != 'ADMIN' and (e.role not in {'MANAGER','SALES','SUPPORT','WAREHOUSE'} or not e.phone_extension or not e.phone_extension.isascii() or not e.phone_extension.isdigit() or not 2 <= len(e.phone_extension) <= 8):
        raise HTTPException(403,'داخلی معتبر برای حساب شما ثبت نشده است')
    return e

def ai_visible(e):
    return e.role == 'ADMIN' or e.phone_extension == '300'


@router.post('/api/v1/ai-analytics/completed',dependencies=[Depends(require_api_key)])
async def completed(p:Session, db:AsyncSession=Depends(get_db)):
    if p.ended_at < p.started_at: raise HTTPException(422,'Invalid time range')
    # Keep only known quota headers; never save API credentials.
    quota={k:v[:80] for k,v in p.quota.items() if k=='observed_at' or k.startswith('x-ratelimit-')}
    res=await db.execute(text('''INSERT INTO ai_phone_sessions(id,started_at,ended_at,duration_seconds,end_reason,turns,quota)
    VALUES(:id,:start,:end,:duration,:reason,CAST(:turns AS jsonb),CAST(:quota AS jsonb)) ON CONFLICT(id) DO NOTHING RETURNING id'''),
    dict(id=p.id,start=p.started_at,end=p.ended_at,duration=p.duration_seconds,reason=p.end_reason,turns=json.dumps([t.model_dump() for t in p.turns],ensure_ascii=False),quota=json.dumps(quota)))
    if res.scalar_one_or_none() is None:
        await db.rollback(); return {'status':'already_recorded'}
    if any(t.user or t.assistant for t in p.turns):
        db.add(Conversation(id=p.id,channel='VOICE',status='CLOSED',subject='تماس تلفنی دستیار هوشمند',created_at=p.started_at,updated_at=p.ended_at,last_message_at=p.ended_at))
        await db.flush()
        for i,t in enumerate(p.turns):
            stamp=p.started_at+timedelta(microseconds=2*i)
            if t.user: db.add(ConversationMessage(conversation_id=p.id,role='user',content=t.user,created_at=stamp))
            if t.assistant: db.add(ConversationMessage(conversation_id=p.id,role='assistant',content=t.assistant,provider='telephone-gateway',model=t.llm_model or None,created_at=stamp+timedelta(microseconds=1)))
    await db.commit(); return {'status':'recorded'}

def window(period, start, end):
    today=datetime.now(IRAN).date()
    if period=='today': a=b=today
    elif period=='week': a=today-timedelta(days=(today.weekday()+2)%7); b=today
    elif period=='month':
        if not start or not end: raise HTTPException(422,'Month dates required')
        try: a=datetime.strptime(start,'%Y-%m-%d').date(); b=datetime.strptime(end,'%Y-%m-%d').date()
        except ValueError: raise HTTPException(422,'Invalid dates')
        if not 0<=(b-a).days<=31 or b!=today: raise HTTPException(422,'Invalid month range')
    else: a=today-timedelta(days=6); b=today
    return datetime.combine(a,time.min,IRAN),datetime.combine(b+timedelta(days=1),time.min,IRAN)

@router.get('/ai-center',include_in_schema=False,dependencies=[Depends(analytics_reader)])
async def page():
    return FileResponse(Path(__file__).resolve().parents[1]/'static'/'ai_center.html',headers={'Cache-Control':'no-store'})

@router.get('/api/v1/ai-analytics/summary',dependencies=[Depends(analytics_reader)])
async def summary(period:Literal['today','week','month','last7']='today',start:str|None=None,end:str|None=None,db:AsyncSession=Depends(get_db), employee:Employee=Depends(analytics_reader)):
    a,b=window(period,start,end); par=dict(a=a,b=b,visible=ai_visible(employee))
    # Separate session and turn aggregates to avoid multiplying durations.
    counts=(await db.execute(text('''SELECT count(*) AS calls,avg(duration_seconds) AS avg_duration,
    count(*) FILTER (WHERE end_reason='goodbye') AS goodbyes,count(*) FILTER (WHERE end_reason='idle') AS idle,
    count(*) FILTER (WHERE end_reason='error') AS errors,count(*) FILTER (WHERE duration_seconds<15) AS short_calls,
    count(*) FILTER (WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(turns) t WHERE t->>'played'='true')) AS answered
    FROM ai_phone_sessions WHERE :visible AND started_at>=:a AND started_at<:b'''),par)).mappings().one()
    turns=(await db.execute(text('''SELECT count(*) AS turns,count(*) FILTER (WHERE t->>'played'='true') AS replies,
    count(*) FILTER (WHERE coalesce(t->>'user','')='') AS empty_stt,
    count(*) FILTER (WHERE coalesce(t->>'error','')<>'') AS turn_errors,
    count(*) FILTER (WHERE t->>'total_tokens' IS NOT NULL AND t->>'provider'='groq') AS token_samples,
    sum((t->>'total_tokens')::bigint) FILTER (WHERE t->>'provider'='groq') AS tokens,
    sum((t->>'prompt_tokens')::bigint) FILTER (WHERE t->>'provider'='groq') AS input_tokens,
    sum((t->>'completion_tokens')::bigint) FILTER (WHERE t->>'provider'='groq') AS output_tokens,
    avg((t->>'stt_seconds')::float) AS stt,avg((t->>'llm_seconds')::float) AS llm,avg((t->>'tts_seconds')::float) AS tts,
    avg((t->>'stt_seconds')::float+(t->>'llm_seconds')::float+(t->>'tts_seconds')::float) FILTER (WHERE t->>'played'='true') AS response_seconds,
    sum((t->>'audio_seconds')::float) FILTER (WHERE t->>'stt_success'='true') AS stt_audio_seconds,
    sum(greatest(10,(t->>'audio_seconds')::float)) FILTER (WHERE t->>'stt_success'='true' AND t->>'stt_model'='whisper-large-v3') AS v3_billed,
    sum(greatest(10,(t->>'audio_seconds')::float)) FILTER (WHERE t->>'stt_success'='true' AND t->>'stt_model'='whisper-large-v3-turbo') AS turbo_billed,
    sum((t->>'prompt_tokens')::bigint) FILTER (WHERE t->>'provider'='groq' AND t->>'llm_model'='openai/gpt-oss-20b') AS priced_input,
    sum((t->>'completion_tokens')::bigint) FILTER (WHERE t->>'provider'='groq' AND t->>'llm_model'='openai/gpt-oss-20b') AS priced_output
    FROM ai_phone_sessions s CROSS JOIN LATERAL jsonb_array_elements(s.turns) t WHERE :visible AND s.started_at>=:a AND s.started_at<:b'''),par)).mappings().one()
    days=(await db.execute(text("SELECT (started_at AT TIME ZONE 'Asia/Tehran')::date AS day,count(*) AS calls FROM ai_phone_sessions WHERE :visible AND started_at>=:a AND started_at<:b GROUP BY 1 ORDER BY 1"),par)).mappings().all()
    hours=(await db.execute(text("SELECT extract(hour from started_at AT TIME ZONE 'Asia/Tehran')::int AS hour,count(*) AS calls FROM ai_phone_sessions WHERE :visible AND started_at>=:a AND started_at<:b GROUP BY 1 ORDER BY 1"),par)).mappings().all()
    latest=(await db.execute(text("SELECT id,started_at,duration_seconds,end_reason,jsonb_array_length(turns) AS turns,EXISTS (SELECT 1 FROM jsonb_array_elements(turns) t WHERE t->>'played'='true') AS answered FROM ai_phone_sessions WHERE :visible AND started_at>=:a AND started_at<:b ORDER BY started_at DESC LIMIT 100"),par)).mappings().all()
    quota=(await db.execute(text("SELECT quota FROM ai_phone_sessions WHERE quota<>'{}'::jsonb ORDER BY ended_at DESC LIMIT 1"))).scalar_one_or_none() if employee.role=='ADMIN' else None
    first=(await db.execute(text('SELECT min(started_at) FROM ai_phone_sessions WHERE :visible'),dict(visible=ai_visible(employee)))).scalar_one_or_none()
    daily_tokens=(await db.execute(text("SELECT sum((t->>'total_tokens')::bigint) FROM ai_phone_sessions s CROSS JOIN LATERAL jsonb_array_elements(s.turns) t WHERE :visible AND s.started_at>=:a AND s.started_at<:b AND t->>'provider'='groq' AND t->>'llm_model'='openai/gpt-oss-20b'"),dict(visible=ai_visible(employee),a=datetime.combine(datetime.now(IRAN).date(),time.min,IRAN),b=datetime.combine(datetime.now(IRAN).date()+timedelta(days=1),time.min,IRAN)))).scalar_one_or_none()
    # Configurable list prices, deliberately not guessed where providers disagree.
    inp=os.getenv('AI_COST_INPUT_PER_MILLION','0.17'); out=os.getenv('AI_COST_OUTPUT_PER_MILLION','0.36')
    def num(k): return float(turns[k] or 0)
    cost=None
    if inp and out and int(turns['turns'] or 0)>0:
        try: cost=round(num('priced_input')*float(inp)/1e6+num('priced_output')*float(out)/1e6+(num('v3_billed')*.111+num('turbo_billed')*.04)/3600,6)
        except ValueError: pass
    daymap={x['day']:x['calls'] for x in days}
    dates=[a.date()+timedelta(days=i) for i in range((b-a).days)]
    return dict(scope='all' if employee.role=='ADMIN' else employee.phone_extension,counts=dict(counts),turns=dict(turns),days=[dict(day=d,calls=daymap.get(d,0)) for d in dates],hours=[dict(hour=i,calls=next((x['calls'] for x in hours if x['hour']==i),0)) for i in range(24)],latest=[dict(x) for x in latest],quota=quota,first_recorded=first,estimated_cost=cost,today_local_tokens=daily_tokens,period_start=a,period_end=b)

@router.get('/api/v1/ai-analytics/sessions/{sid}',dependencies=[Depends(analytics_reader)])
async def detail(sid:UUID,db:AsyncSession=Depends(get_db),employee:Employee=Depends(analytics_reader)):
    if not ai_visible(employee): raise HTTPException(404,'تماس پیدا نشد')
    row=(await db.execute(text('SELECT * FROM ai_phone_sessions WHERE id=:id'),dict(id=sid))).mappings().one_or_none()
    if row is None: raise HTTPException(404,'تماس پیدا نشد')
    result=dict(row)
    if employee.role!='ADMIN': result.pop('quota',None)
    return result

# Appended to existing analytics module; existing access guards remain intact.
from app.models.telephony_call import TelephonyCall
from sqlalchemy import select, or_, and_

def _cc_time(v):
    try:
        dt=datetime.fromisoformat(str(v).replace('Z','+00:00'))
        return dt if dt.tzinfo else dt.replace(tzinfo=IRAN)
    except (ValueError,TypeError): return None

def _cc_candidates(session, calls):
    out=[]
    for c in calls:
        if c.status!='answered': continue
        start=_cc_time(c.answer_time) or _cc_time(c.start_time)
        end=_cc_time(c.end_time)
        if start is None or end is None: continue
        if abs((start-session['started_at']).total_seconds())<=12 and abs((end-session['ended_at']).total_seconds())<=8 and abs(c.billsec_seconds-session['duration_seconds'])<=12:
            out.append(c)
    return out

@router.get('/api/v1/ai-analytics/recording-candidates')
async def cc_recording_candidates(employee:Employee=Depends(analytics_reader),db:AsyncSession=Depends(get_db)):
    if employee.role!='ADMIN': raise HTTPException(403,'فقط مدیر سیستم')
    sessions=(await db.execute(text('SELECT id,started_at,ended_at,duration_seconds FROM ai_phone_sessions ORDER BY started_at DESC LIMIT 300'))).mappings().all()
    calls=(await db.scalars(select(TelephonyCall).where(or_(TelephonyCall.extension=='300',TelephonyCall.source_number=='300',TelephonyCall.destination_number=='300')).order_by(TelephonyCall.start_time.desc()).limit(3000))).all()
    matches={str(s['id']):_cc_candidates(s,calls) for s in sessions}
    from collections import Counter
    uses=Counter(str(c.id) for cs in matches.values() for c in cs)
    result={}
    for sid,cs in matches.items():
        if len(cs)!=1 or uses[str(cs[0].id)]!=1: continue
        c=cs[0]
        result[sid]=dict(id=str(c.id),source=c.source_number,destination=c.destination_number,caller=c.caller_name,start=c.start_time,answer=c.answer_time,end=c.end_time,billsec=c.billsec_seconds,recordings=len(c.recordings or []))
    return {'items':result,'method':'unique_time_candidate','timezone_assumption':'Asia/Tehran for CDR without offset'}

@router.get('/api/v1/ai-analytics/contact-overview')
async def cc_overview(period:Literal['today','week','last7']='today',employee:Employee=Depends(analytics_reader),db:AsyncSession=Depends(get_db)):
    a,b=window(period,None,None)
    stmt=select(TelephonyCall)
    if employee.role!='ADMIN':
        ext=employee.phone_extension
        stmt=stmt.where(or_(TelephonyCall.extension==ext,and_(TelephonyCall.direction=='internal',or_(TelephonyCall.source_number==ext,TelephonyCall.destination_number==ext))))
    # CDR start_time is text in the existing schema. Bound the SQL scan by date prefix.
    stmt=stmt.where(TelephonyCall.start_time >= (a-timedelta(days=1)).date().isoformat(),TelephonyCall.start_time < (b+timedelta(days=1)).date().isoformat())
    rows=(await db.scalars(stmt)).all()
    rows=[c for c in rows if (dt:=_cc_time(c.start_time)) is not None and a<=dt<b]
    from collections import Counter
    counts=Counter(c.status for c in rows); directions=Counter(c.direction for c in rows)
    answered=[c for c in rows if c.status=='answered']; extstats={}
    for c in rows:
        ext=(employee.phone_extension if employee.role!='ADMIN' else c.extension) or 'نامشخص'
        d=extstats.setdefault(ext,dict(extension=ext,total=0,answered=0,missed=0,seconds=0))
        d['total']+=1; d['answered']+=int(c.status=='answered'); d['missed']+=int(c.status=='missed'); d['seconds']+=c.billsec_seconds if c.status=='answered' else 0
    estmt=select(Employee).where(Employee.is_active.is_(True),Employee.phone_extension.is_not(None))
    if employee.role!='ADMIN': estmt=estmt.where(Employee.id==employee.id)
    staff=[dict(extension=e.phone_extension,name=e.full_name) for e in (await db.scalars(estmt)).all()]
    ai=(await db.execute(text('SELECT count(*) FROM ai_phone_sessions WHERE :visible AND started_at>=:a AND started_at<:b'),dict(visible=ai_visible(employee),a=a,b=b))).scalar_one()
    return dict(scope='all' if employee.role=='ADMIN' else employee.phone_extension,total=len(rows),answered=len(answered),missed=counts['missed'],no_answer=counts['no_answer'],other=len(rows)-len(answered)-counts['missed']-counts['no_answer'],directions=dict(directions),avg_billsec=sum(c.billsec_seconds for c in answered)/len(answered) if answered else None,total_billsec=sum(c.billsec_seconds for c in answered),ai_sessions=ai,extensions=sorted(extstats.values(),key=lambda d:-d['total']),staff=staff,hours=[sum(1 for c in rows if _cc_time(c.start_time).astimezone(IRAN).hour==i) for i in range(24)],can_recordings=employee.role=='ADMIN')

