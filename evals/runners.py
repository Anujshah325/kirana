"""Calls the app's own AI services for one labelled sample, so the eval
measures exactly what production runs (same prompts, models, parsing).

Every model call goes through `_cached`: the key contains the input, the
model and the prompt version, so changing any of them re-runs only what
changed."""
import time

from app.ai.prompts import load_prompt
from app.core.config import settings
from app.services import ocr_service, speech_service, vision_ai_service
from evals import cache, dataset

PROMPT = {"voice_order": "voice_order", "voice_log": "voice_log", "voice_sale": "voice_sale",
          "label": "label", "banner": "banner", "bill": "bill"}
MODEL = {
    "voice_order": lambda: settings.NVIDIA_LLM_MODEL, "voice_log": lambda: settings.NVIDIA_LLM_MODEL,
    "voice_sale": lambda: settings.NVIDIA_LLM_MODEL, "label": lambda: settings.NVIDIA_VISION_MODEL,
    "banner": lambda: settings.NVIDIA_VISION_MODEL, "bill": lambda: settings.NVIDIA_VISION_MODEL,
}


class Timing:
    def __init__(self):
        self.ms = 0
        self.cached_all = True

    def add(self, ms: int, hit: bool):
        self.ms += ms
        self.cached_all = self.cached_all and hit


async def _cached(use_cache: bool, timing: Timing, parts: list, call):
    k = cache.key(*parts)
    if use_cache and (hit := cache.get(k)) is not None:
        timing.add(hit["latency_ms"], True)
        return hit["value"]
    started = time.perf_counter()
    value = await call()
    ms = int((time.perf_counter() - started) * 1000)
    cache.put(k, {"value": value, "latency_ms": ms})
    timing.add(ms, False)
    return value


async def transcript_for(sample: dataset.Sample, use_audio: bool, use_cache: bool, timing: Timing) -> str:
    """Speech-to-text from the recording, or the labelled transcript when
    evaluating the parsing step on its own ("text" mode)."""
    if not use_audio:
        return sample.label["transcript"]
    path = sample.file
    return await _cached(
        use_cache, timing, ["stt", cache.file_hash(path), settings.NVIDIA_TRANSCRIBE_MODEL],
        lambda: speech_service.transcribe_audio(path.read_bytes(), filename=f"audio{path.suffix}"),
    )


async def run_sample(feature: str, sample: dataset.Sample, mode: str, use_cache: bool = True) -> dict:
    """Returns {"output": dict | None, "error": str | None, "latency_ms": int, "cached": bool, "mode": str}."""
    timing = Timing()
    use_audio = mode == "full" and sample.file is not None
    out, error = None, None
    try:
        if feature == "stt":
            out = {"transcript": await transcript_for(sample, True, use_cache, timing)}
        elif feature in ("voice_order", "voice_log", "voice_sale"):
            transcript = await transcript_for(sample, use_audio, use_cache, timing)
            ident = [feature, transcript, MODEL[feature](), load_prompt(PROMPT[feature]).id, settings.NVIDIA_GUIDED_JSON]
            call = {
                "voice_order": lambda: speech_service.parse_order_from_transcript(transcript),
                "voice_log": lambda: speech_service.parse_voice_log(transcript),
                "voice_sale": lambda: speech_service.parse_voice_sale_log(transcript, allow_fallback=False),
            }[feature]
            parsed = await _cached(use_cache, timing, ident, call)
            out = {"items": parsed, "transcript": transcript} if feature == "voice_order" else {**parsed, "transcript": transcript}
        else:
            path = sample.file
            ident = [feature, cache.file_hash(path), MODEL[feature](), load_prompt(PROMPT[feature]).id]
            service = {"label": vision_ai_service.extract_product_label,
                       "banner": vision_ai_service.extract_shop_banner,
                       "bill": ocr_service.parse_bill_image}[feature]
            media = {"png": "image/png", "webp": "image/webp"}.get(path.suffix.lstrip(".").lower(), "image/jpeg")
            out = await _cached(use_cache, timing, ident, lambda: service(path.read_bytes(), media))
    except Exception as exc:  # noqa: BLE001 -- a failed call is a result, not a crash
        error = f"{type(exc).__name__}: {getattr(exc, 'cause', None) or getattr(exc, 'detail', exc)}"
    return {"output": out, "error": error, "latency_ms": timing.ms, "cached": timing.cached_all and out is not None,
            "mode": "full" if use_audio else "text" if feature != "stt" and feature.startswith("voice") else "image"}
