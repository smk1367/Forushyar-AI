import asyncio
import json
import os
import struct
import time
import collections
import numpy as np
import websockets
import httpx
import edge_tts
from dotenv import load_dotenv

load_dotenv()

SM = os.environ["SPEECHMATICS_API_KEY"]
GROQ = os.environ["GROQ_API_KEY"]
HOST = "127.0.0.1"
PORT = 9073
FRAME = 320

def log(*args):
    print(*args, flush=True)

def packet(kind, data=b""):
    return struct.pack("!BH", kind, len(data)) + data

async def read_audio(reader, queue):
    try:
        while True:
            h = await reader.readexactly(3)
            kind, size = struct.unpack("!BH", h)
            data = await reader.readexactly(size)
            if kind in (0, 255):
                break
            if kind == 16:
                for i in range(0, len(data), FRAME):
                    frame = data[i:i+FRAME]
                    if len(frame) == FRAME:
                        if queue.full():
                            queue.get_nowait()
                        queue.put_nowait(frame)
    except (EOFError, ConnectionError):
        pass
    finally:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(None)

async def speak(writer, text):
    start = time.monotonic()

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-loglevel", "error",
        "-f", "mp3", "-probesize", "4096",
        "-analyzeduration", "0", "-i", "pipe:0",
        "-ac", "1", "-ar", "8000",
        "-f", "s16le", "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE
    )

    async def feed():
        try:
            tts = edge_tts.Communicate(
                text, "fa-IR-DilaraNeural"
            )
            async for chunk in tts.stream():
                if chunk["type"] == "audio":
                    proc.stdin.write(chunk["data"])
                    await proc.stdin.drain()
        finally:
            proc.stdin.close()

    task = asyncio.create_task(feed())
    first = True

    try:
        while True:
            try:
                frame = await proc.stdout.readexactly(FRAME)
            except asyncio.IncompleteReadError:
                break

            if first:
                log("TTS FIRST PCM:",
                    round(time.monotonic()-start, 3))
                first = False

            writer.write(packet(16, frame))
            await writer.drain()
            await asyncio.sleep(0.02)

        await task
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if proc.returncode is None:
            proc.kill()
        await proc.wait()

async def recognize(queue):
    async with websockets.connect(
        "wss://eu.rt.speechmatics.com/v2",
        additional_headers={
            "Authorization": "Bearer " + SM
        },
        open_timeout=10
    ) as ws:

        await ws.send(json.dumps({
            "message": "StartRecognition",
            "audio_format": {
                "type": "raw",
                "encoding": "pcm_s16le",
                "sample_rate": 8000
            },
            "transcription_config": {
                "language": "fa",
                "enable_partials": True,
                "max_delay": 0.7
            }
        }))

        while True:
            msg = json.loads(
                await asyncio.wait_for(ws.recv(), 10)
            )
            if msg["message"] == "RecognitionStarted":
                break
            if msg["message"] == "Error":
                raise RuntimeError("STT START ERROR")

        log("STT LIVE READY - SPEAK NOW")

        finals = []

        async def receive():
            async for raw in ws:
                msg = json.loads(raw)
                kind = msg.get("message")
                text = msg.get(
                    "metadata", {}
                ).get("transcript", "")

                if kind == "AddPartialTranscript" and text:
                    log("PARTIAL:", text)

                if kind == "AddTranscript" and text:
                    finals.append(text)

                if kind == "EndOfTranscript":
                    return

                if kind == "Error":
                    raise RuntimeError("STT ERROR")

        task = asyncio.create_task(receive())

        pre = collections.deque(maxlen=20)
        started = False
        quiet = 0
        voiced = 0
        seq = 0
        frames = 0

        try:
            while True:
                frame = await asyncio.wait_for(
                    queue.get(), 25
                )

                if frame is None:
                    return None

                samples = np.frombuffer(
                    frame, dtype="<i2"
                ).astype(np.float32)

                rms = float(np.sqrt(
                    np.mean(samples*samples)
                ))

                hot = rms > 170

                if not started:
                    pre.append(frame)
                    voiced = voiced+1 if hot else 0

                    if voiced < 3:
                        continue

                    started = True
                    log("SPEECH START")

                    for item in pre:
                        await ws.send(item)
                        seq += 1
                    continue

                await ws.send(frame)
                seq += 1
                frames += 1

                quiet = 0 if hot else quiet+1

                if quiet >= 25 or frames >= 750:
                    break

            end = time.monotonic()

            await ws.send(json.dumps({
                "message": "EndOfStream",
                "last_seq_no": seq
            }))

            await asyncio.wait_for(task, 10)

            text = " ".join(finals).strip()

            log("STT FINAL:", text)
            log("STT FINAL DELAY:",
                round(time.monotonic()-end, 3))

            return text

        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(
                task, return_exceptions=True
            )

async def answer(client, history):
    start = time.monotonic()

    response = await client.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": "Bearer " + GROQ},
        json={
            "model": "openai/gpt-oss-20b",
            "reasoning_effort": "low",
            "messages": history,
            "max_completion_tokens": 512,
            "temperature": 0.2
        }
    )

    response.raise_for_status()

    text = response.json()["choices"][0]["message"]["content"]

    log("LLM DELAY:",
        round(time.monotonic()-start, 3))

    log("ANSWER:", text)

    return text or "لطفاً دوباره بفرمایید."

async def call(reader, writer):
    log("PHONE CONNECTED")

    queue = asyncio.Queue(maxsize=1500)
    task = asyncio.create_task(
        read_audio(reader, queue)
    )

    history = [{
        "role": "system",
        "content": (
            "تو دستیار آزمایشی رابیتس لوتوس هستی. "
            "فارسی محاوره ای ایرانی و طبیعی صحبت کن. "
            "پاسخ کوتاه و مرتبط، حداکثر دو جمله. "
            "تاریخچه مکالمه را حفظ کن. "
            "قیمت و موجودی را حدس نزن. "
            "این تماس فقط برای آزمایش مکالمه است."
        )
    }]

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            await speak(
                writer,
                "سلام، به رابیتس لوتوس خوش اومدین. بفرمایید."
            )

            while not task.done():

                while not queue.empty():
                    queue.get_nowait()

                if task.done():
                    break

                text = await recognize(queue)

                if text is None:
                    break

                if not text:
                    continue

                history.append({
                    "role": "user",
                    "content": text
                })

                reply = await answer(
                    client, history[-15:]
                )

                history.append({
                    "role": "assistant",
                    "content": reply
                })

                await speak(writer, reply)

    except Exception as exc:
        log("CALL ERROR:", type(exc).__name__)

    finally:
        task.cancel()
        await asyncio.gather(
            task, return_exceptions=True
        )
        writer.close()
        await writer.wait_closed()
        log("PHONE DISCONNECTED")

async def main():
    server = await asyncio.start_server(
        call, HOST, PORT
    )

    log("REALTIME PHONE READY", HOST, PORT)

    async with server:
        await server.serve_forever()

asyncio.run(main())
