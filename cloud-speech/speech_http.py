"""Private speech HTTP adapter for the existing Forushyar voice endpoint."""
import asyncio
import os
import threading
from contextlib import asynccontextmanager

import requests
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

import gateway as g
from piper import PiperVoice

MAX_UPLOAD = 25 * 1024 * 1024
SYNTH_LOCK = threading.Lock()

@asynccontextmanager
async def lifespan(app):
    if not os.getenv('GROQ_API_KEY'):
        raise RuntimeError('GROQ_API_KEY missing')
    if not callable(getattr(g, 'synth_preferred', None)):
        raise RuntimeError('Snapshot must contain Dilara synth_preferred')
    g.VOICE = await asyncio.to_thread(PiperVoice.load, '/models/fa_IR-amir-medium.onnx', use_cuda=False)
    yield

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

@app.get('/health')
@app.get('/health/live')
@app.get('/health/ready')
def health():
    return {'status': 'ready', 'stt': 'whisper-large-v3', 'tts': 'Dilara / Piper', 'upstream_verified': False}

@app.post('/v1/audio/transcriptions')
async def transcriptions(audio: UploadFile = File(...), language: str = Form('fa')):
    if language not in ('fa', 'auto', 'en'):
        raise HTTPException(422, 'Unsupported language')
    try:
        raw = await audio.read(MAX_UPLOAD + 1)
    finally:
        await audio.close()
    if not raw or len(raw) > MAX_UPLOAD:
        raise HTTPException(413 if raw else 422, 'Invalid audio size')
    data = {'model': 'whisper-large-v3', 'temperature': '0', 'response_format': 'json'}
    if language != 'auto':
        data['language'] = language
    if language == 'fa':
        data['prompt'] = 'فارسی ایران، رابیتس لوتوس، راویز، سیزده ستون، وزن، گرم، تومان.'
    try:
        r = await asyncio.to_thread(requests.post, 'https://api.groq.com/openai/v1/audio/transcriptions',
            headers={'Authorization': 'Bearer ' + os.environ['GROQ_API_KEY']},
            files={'file': (audio.filename or 'audio.wav', raw, audio.content_type or 'application/octet-stream')},
            data=data, timeout=(5, 60))
        r.raise_for_status()
        text = r.json().get('text', '').strip()
    except (requests.RequestException, ValueError, AttributeError):
        raise HTTPException(502, 'Speech provider unavailable')
    if not text:
        raise HTTPException(422, 'Empty transcript')
    return {'text': text, 'model': 'whisper-large-v3'}

class SpeechInput(BaseModel):
    text: str = Field(min_length=1, max_length=12000)

def synth_wav(text):
    # Existing gateway truncates to 500 chars. Split long replies to avoid silent loss.
    import textwrap
    parts = textwrap.wrap(text, width=240, break_long_words=False, break_on_hyphens=False)
    with SYNTH_LOCK:
        pcm = b''.join(g.synth_preferred(part) for part in parts)
    if not pcm:
        raise RuntimeError('Empty speech')
    return g.wav_bytes(pcm)

@app.post('/v1/audio/speech')
async def speech(payload: SpeechInput):
    # Bound cloud work per request; long web answers should be shortened before TTS.
    if len(payload.text) > 1800:
        raise HTTPException(422, 'Speech text too long')
    try:
        wav = await asyncio.to_thread(synth_wav, payload.text)
    except Exception:
        raise HTTPException(502, 'Speech synthesis failed')
    return Response(content=wav, media_type='audio/wav')
