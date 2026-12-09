import asyncio
import os
from dotenv import load_dotenv
load_dotenv()
import json
import time
import edge_tts
import websockets

TEXT = (
    "سلام وقت بخیر. قیمت رابیتس سیزده ستون "
    "هشتصد و بیست گرمی چنده؟ "
    "رابیتس نهصد و هفتاد گرمی هم دارین؟"
)

URL = "wss://eu.rt.speechmatics.com/v2"

async def main():
    key = os.getenv("SPEECHMATICS_API_KEY", "").strip()

    if not key:
        print("API KEY REQUIRED")
        return

    print("GENERATING PERSIAN TEST AUDIO")

    await edge_tts.Communicate(
        TEXT,
        "fa-IR-DilaraNeural"
    ).save("test-fa.mp3")

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error",
        "-i", "test-fa.mp3",
        "-f", "s16le",
        "-ac", "1",
        "-ar", "8000",
        "pipe:1",
        stdout=asyncio.subprocess.PIPE
    )

    pcm, _ = await proc.communicate()

    if proc.returncode != 0 or not pcm:
        raise RuntimeError("Audio conversion failed")

    print("AUDIO DURATION:", round(len(pcm)/16000, 2))

    start = time.monotonic()

    async with websockets.connect(
        URL,
        additional_headers={
            "Authorization": "Bearer " + key
        },
        open_timeout=10
    ) as ws:

        print("WEBSOCKET CONNECTED:",
              round(time.monotonic()-start, 3))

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
            data = json.loads(
                await asyncio.wait_for(ws.recv(), 15)
            )

            print("SERVER:", data.get("message"))

            if data.get("message") == "RecognitionStarted":
                break

            if data.get("message") == "Error":
                print(data)
                return

        audio_start = time.monotonic()
        audio_end = None
        first = True
        finals = []

        async def receive():
            nonlocal first

            async for raw in ws:
                data = json.loads(raw)
                kind = data.get("message")

                if kind in (
                    "AddTranscript",
                    "AddPartialTranscript"
                ):
                    text = data.get(
                        "metadata", {}
                    ).get("transcript", "")

                    elapsed = time.monotonic()-audio_start

                    if first and text:
                        print(
                            "FIRST TEXT:",
                            round(elapsed, 3), "s"
                        )
                        first = False

                    print(
                        round(elapsed, 3),
                        kind,
                        text
                    )

                    if kind == "AddTranscript":
                        finals.append(text)

                elif kind == "EndOfTranscript":
                    print(
                        "FINALIZATION DELAY:",
                        round(time.monotonic()-audio_end, 3)
                        if audio_end else "N/A"
                    )
                    return

                elif kind == "Error":
                    raise RuntimeError(str(data))

        task = asyncio.create_task(receive())

        try:
            seq = 0

            for pos in range(0, len(pcm), 320):
                chunk = pcm[pos:pos+320]
                await ws.send(chunk)
                seq += 1

                deadline = audio_start + min(
                    pos+len(chunk), len(pcm)
                )/16000

                await asyncio.sleep(max(
                    0, deadline-time.monotonic()
                ))

            audio_end = time.monotonic()

            await ws.send(json.dumps({
                "message": "EndOfStream",
                "last_seq_no": seq
            }))

            await asyncio.wait_for(task, 15)

            print("FINAL TRANSCRIPT:", " ".join(finals))
            print("REALTIME STT TEST COMPLETE")

        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(
                    task, return_exceptions=True
                )

asyncio.run(main())
