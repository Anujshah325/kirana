"""Check that the configured Amazon Bedrock models still answer.

    uv run python -m evals.probe              # BEDROCK_MODEL and VISION_MODEL from .env / defaults
    uv run python -m evals.probe --list       # also try to list the models your key can see

Providers retire models (the original NVIDIA defaults were retired in 2026, which
silently broke every AI feature; Kimi K2.5 on Bedrock is "Legacy" with an end-of-life
date of 2027-04-25). Run this after changing keys, region or models and now and then;
exit code 1 if any model is unavailable. Each model is called once with a tiny request.
There is no speech check: Bedrock has no speech-to-text model."""
import argparse
import asyncio
import base64
import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openai import AsyncOpenAI  # noqa: E402

from app.core.config import settings  # noqa: E402


def _png() -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 0, 0)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _why(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    detail = (body.get("detail") or body.get("message")) if isinstance(body, dict) else None
    return f"{type(exc).__name__} {getattr(exc, 'status_code', '')} {detail or exc}"[:200]


async def check(label: str, model: str, call) -> bool:
    started = time.perf_counter()
    try:
        await call()
        print(f"OK    {label:7} {model}  ({int((time.perf_counter() - started) * 1000)} ms)")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  {label:7} {model}\n        {_why(exc)}")
        return False


async def main(list_models: bool) -> int:
    if not settings.AWS_BEARER_TOKEN_BEDROCK:
        print("AWS_BEARER_TOKEN_BEDROCK is not set in .env")
        return 2
    print(f"Amazon Bedrock, region {settings.AWS_REGION}: {settings.bedrock_base_url()}")
    client = AsyncOpenAI(base_url=settings.bedrock_base_url(), api_key=settings.AWS_BEARER_TOKEN_BEDROCK,
                         max_retries=0, timeout=60)
    if list_models:
        try:
            ids = sorted(m.id for m in (await client.models.list()).data)
            print(f"{len(ids)} models listed for this key:\n  " + "\n  ".join(ids) + "\n")
        except Exception as exc:  # noqa: BLE001
            print(f"Could not list models here ({_why(exc)}). See the Bedrock console instead.\n")
    text = lambda: client.chat.completions.create(model=settings.BEDROCK_MODEL, max_tokens=50,
                                                  messages=[{"role": "user", "content": "hi"}])
    vision = lambda: client.chat.completions.create(model=settings.VISION_MODEL, max_tokens=50, messages=[{
        "role": "user", "content": [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_png()}"}},
                                    {"type": "text", "text": "colour?"}]}])
    results = [
        await check("text", settings.BEDROCK_MODEL, text),
        await check("vision", settings.VISION_MODEL, vision),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().list)))
