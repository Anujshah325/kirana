"""Check that the three configured AI models still answer.

    uv run python -m evals.probe              # the 3 models in .env / defaults
    uv run python -m evals.probe --list       # also list every model your key can see

Providers retire models (the original Llama 3.1 8B / Llama 3.2 Vision defaults were
retired in 2026, which silently broke every AI feature). Run this after changing
keys or models and now and then; exit code 1 if any model is unavailable.
Listing a model does NOT mean it works for your account, so each is called once."""
import argparse
import asyncio
import base64
import io
import struct
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openai import AsyncOpenAI  # noqa: E402

from app.core.config import settings  # noqa: E402


def _png() -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 0, 0)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _silent_wav() -> io.BytesIO:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h", 0) * 16000)
    out.seek(0)
    out.name = "probe.wav"
    return out


def _why(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    detail = body.get("detail") if isinstance(body, dict) else None
    return f"{type(exc).__name__} {getattr(exc, 'status_code', '')} {detail or exc}"[:200]


async def check(client, label: str, model: str, call) -> bool:
    started = time.perf_counter()
    try:
        await call()
        print(f"OK    {label:7} {model}  ({int((time.perf_counter() - started) * 1000)} ms)")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  {label:7} {model}\n        {_why(exc)}")
        return False


async def main(list_models: bool) -> int:
    if not settings.NVIDIA_API_KEY:
        print("NVIDIA_API_KEY is not set in .env")
        return 2
    client = AsyncOpenAI(base_url=settings.NVIDIA_BASE_URL, api_key=settings.NVIDIA_API_KEY, max_retries=0, timeout=60)
    if list_models:
        ids = sorted(m.id for m in (await client.models.list()).data)
        print(f"{len(ids)} models listed for this key:\n  " + "\n  ".join(ids) + "\n")
    text = lambda: client.chat.completions.create(model=settings.NVIDIA_LLM_MODEL, max_tokens=5,
                                                  messages=[{"role": "user", "content": "hi"}])
    vision = lambda: client.chat.completions.create(model=settings.NVIDIA_VISION_MODEL, max_tokens=5, messages=[{
        "role": "user", "content": [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_png()}"}},
                                    {"type": "text", "text": "colour?"}]}])
    speech = lambda: client.audio.transcriptions.create(model=settings.NVIDIA_TRANSCRIBE_MODEL, file=_silent_wav())
    results = [
        await check(client, "text", settings.NVIDIA_LLM_MODEL, text),
        await check(client, "vision", settings.NVIDIA_VISION_MODEL, vision),
        await check(client, "speech", settings.NVIDIA_TRANSCRIBE_MODEL, speech),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().list)))
