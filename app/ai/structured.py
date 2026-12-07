"""The two ways the app calls a model, both recorded as an AICall:

  * complete_json(): chat/vision call -> JSON -> validated with a Pydantic
    schema. If the reply isn't valid JSON of the right shape, the model is
    asked ONCE to correct itself, then the call fails.
  * transcribe(): speech-to-text.

Network-level retries (timeouts, 429, 5xx) are done by the OpenAI client
(NVIDIA_MAX_RETRIES), not here. Failures raise AIUnavailable (HTTP 502)
with a message that is safe to show the user."""
import hashlib
import io
import re
import time
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.ai import client as ai_client
from app.ai import context
from app.ai.jsonparse import parse_json
from app.ai.prompts import Prompt
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.logging_config import get_logger
from app.models.ai_call import AICall

logger = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)


class AIUnavailable(AppException):
    """`detail` is safe to show users; `cause` is the technical reason
    (provider error, invalid output) for logs and the eval runner only."""

    def __init__(self, message: str, cause: str | None = None):
        super().__init__(502, message)
        self.cause = cause


def mask_numbers(text: str | None) -> str | None:
    """10-digit numbers (phones) -> ******1234 before being stored."""
    return re.sub(r"\d{6}(\d{4})", r"******\1", text) if text else text


def bytes_ref(data: bytes, **extra) -> dict:
    """Reference to a binary input without storing it."""
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), **extra}


async def _record(**fields) -> None:
    """Saves the AICall. Logging must never break the feature."""
    if not settings.AI_CALL_LOGGING:
        return
    try:
        call = AICall(user_id=context.user_id(), **fields)
        await call.insert()
        context.add_call(call.id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not record AI call: %s", exc)


def _usage(response) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    return (getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0)


async def complete_json(
    *,
    feature: str,
    prompt: Prompt,
    messages: list[dict],
    schema: type[T],
    model: str,
    max_tokens: int,
    timeout: float,
    fail_message: str,
    input_ref: dict | None = None,
    temperature: float = 0.0,
    guided: bool = False,
) -> T:
    started = time.perf_counter()
    msgs = list(messages)
    raw, error, parsed, retries = None, None, None, 0
    tokens_in = tokens_out = 0
    result: T | None = None
    extra = {}
    if guided and settings.NVIDIA_GUIDED_JSON:
        extra["extra_body"] = {"nvext": {"guided_json": schema.model_json_schema()}}

    for attempt in range(2):  # the original ask + one repair
        try:
            response = await ai_client.get_client().chat.completions.create(
                model=model, messages=msgs, max_tokens=max_tokens,
                temperature=temperature, timeout=timeout, **extra,
            )
        except Exception as exc:  # noqa: BLE001 -- not configured, network, provider error
            error = f"{type(exc).__name__}: {exc}"
            break
        raw = response.choices[0].message.content or ""
        t_in, t_out = _usage(response)
        tokens_in += t_in
        tokens_out += t_out
        try:
            parsed = parse_json(raw)
            result = schema.model_validate(parsed)
            error = None
            break
        except (ValueError, ValidationError) as exc:
            error = f"invalid output: {str(exc)[:300]}"
            if attempt == 0:
                retries = 1
                msgs += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": (
                        f"That reply was not valid ({str(exc)[:300]}). "
                        "Reply again with ONLY the corrected JSON, matching the format requested."
                    )},
                ]

    await _record(
        feature=feature, model=model, prompt_version=prompt.id,
        input_ref=input_ref or {}, raw_output=mask_numbers((raw or "")[:2000]) if raw is not None else None,
        parsed_output=result.model_dump(mode="json") if result is not None else None,
        parse_ok=result is not None, retries=retries, error=error,
        latency_ms=int((time.perf_counter() - started) * 1000),
        tokens_in=tokens_in or None, tokens_out=tokens_out or None,
    )
    if result is None:
        logger.error("%s failed: %s", feature, error)
        raise AIUnavailable(fail_message, cause=error)
    return result


async def transcribe(audio_bytes: bytes, filename: str, fail_message: str) -> str:
    started = time.perf_counter()
    text, error = None, None
    try:
        audio_file = io.BytesIO(audio_bytes)
        audio_file.name = filename
        response = await ai_client.get_client().audio.transcriptions.create(
            model=settings.NVIDIA_TRANSCRIBE_MODEL, file=audio_file, temperature=0, timeout=15.0,
        )
        text = response.text
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    await _record(
        feature="transcribe", model=settings.NVIDIA_TRANSCRIBE_MODEL, prompt_version=None,
        input_ref=bytes_ref(audio_bytes, ext=ext),
        raw_output=mask_numbers((text or "")[:2000]) if text is not None else None,
        parsed_output=None, parse_ok=text is not None, error=error,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    if text is None:
        # Never substitute a canned transcript: it would silently create
        # orders/ledger entries/prospects from made-up text.
        logger.error("Audio transcription failed: %s", error)
        raise AIUnavailable(fail_message, cause=error)
    return text
