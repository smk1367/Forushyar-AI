"""Opt-in, authenticated ingestion of telephone conversation transcripts."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_api_key
from app.db.session import get_db
from app.models.conversation import Conversation, ConversationMessage

router = APIRouter(prefix='/api/v1/phone', tags=['Telephone assistant'], dependencies=[Depends(require_api_key)])

class Turn(BaseModel):
    user: str = Field(min_length=1, max_length=2000)
    assistant: str = Field(min_length=1, max_length=12000)

class PhoneLog(BaseModel):
    conversation_id: UUID
    turns: list[Turn] = Field(min_length=1, max_length=100)

@router.post('/completed')
async def completed(payload: PhoneLog, session: AsyncSession = Depends(get_db)):
    if await session.get(Conversation, payload.conversation_id) is not None:
        return {'status': 'already_recorded'}
    now = datetime.now(timezone.utc)
    session.add(Conversation(id=payload.conversation_id, channel='VOICE', status='CLOSED',
                             subject='تماس تلفنی دستیار هوشمند', last_message_at=now))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        if await session.get(Conversation, payload.conversation_id) is not None:
            return {'status':'already_recorded'}
        raise HTTPException(409,'Could not create telephone conversation')
    for i, turn in enumerate(payload.turns):
        session.add(ConversationMessage(conversation_id=payload.conversation_id,
            role='user', content=turn.user, created_at=now+timedelta(microseconds=2*i)))
        session.add(ConversationMessage(conversation_id=payload.conversation_id,
            role='assistant', content=turn.assistant, provider='telephone-gateway',
            created_at=now+timedelta(microseconds=2*i+1)))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if await session.get(Conversation, payload.conversation_id) is not None:
            return {'status':'already_recorded'}
        raise HTTPException(409,'Could not save telephone conversation')
    return {'status':'recorded','conversation_id':str(payload.conversation_id)}
