import re

from app.ai import schemas
from app.ai.prompts import load_prompt
from app.ai.structured import AIUnavailable, complete_json, mask_numbers, transcribe
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

# Prompts are versioned files in app/ai/prompts; every call is recorded
# (see app.models.ai_call.AICall) with the model and prompt version used.

_TEXT_TIMEOUT = 15.0


async def transcribe_audio(audio_bytes: bytes, filename: str = "audio.wav") -> str:
    """Module 4 - Voice Ordering & Module 7 Fallback A: speech-to-text for
    uploaded recordings. Amazon Bedrock has no speech model, so this is
    refused with a "type it instead" message until a speech service is
    added (see app.ai.structured.transcribe). Screens that turn speech into
    text in the browser send the transcript instead and still work."""
    return await transcribe(
        audio_bytes, filename, fail_message="Speech recognition is unavailable right now — please try again"
    )


async def _complete(feature: str, prompt_name: str, transcript: str, schema, max_tokens: int, fail_message: str):
    prompt = load_prompt(prompt_name)
    return await complete_json(
        feature=feature,
        prompt=prompt,
        messages=[{"role": "user", "content": prompt.render(transcript=transcript)}],
        schema=schema,
        model=settings.BEDROCK_MODEL,
        max_tokens=max_tokens,
        timeout=_TEXT_TIMEOUT,
        fail_message=fail_message,
        input_ref={"transcript": mask_numbers(transcript[:1000])},
    )


async def parse_order_from_transcript(transcript: str) -> list[dict]:
    """Turns freeform speech ('1 kg sugar, 2 packets of Parle-G') into
    structured order items via the Bedrock text model (BEDROCK_MODEL)."""
    result = await _complete("voice_order", "voice_order", transcript, schemas.VoiceOrderOut, 500,
                             "Couldn't understand the recording right now — please try again")
    return [item.model_dump() for item in result.items]


async def parse_voice_log(transcript: str) -> dict:
    """Fallback A: turns a freeform spoken note ('Bought vegetables for
    120 rupees') into a structured ledger entry (amount, category,
    description) via the Bedrock text model (BEDROCK_MODEL). Missing or
    malformed fields are normalised so callers always get every key."""
    result = await _complete("voice_log", "voice_log", transcript, schemas.VoiceLogOut, 300,
                             "Couldn't understand the recording right now — please try again")
    data = result.model_dump()
    try:
        amount = float(data.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    try:
        confidence = float(data.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "amount": amount,
        "category": str(data.get("category") or "other"),
        "description": str(data.get("description") or transcript),
        "confidence": confidence,
    }


async def parse_voice_sale_log(transcript: str, allow_fallback: bool = True) -> dict:
    """Parses spoken seller notes ('Rahul phone number 9876543210 bought groceries for 450 rupees')
    into structured shadow-ledger sale fields via the Bedrock text model (BEDROCK_MODEL)."""
    try:
        result = await _complete("voice_sale", "voice_sale", transcript, schemas.VoiceSaleOut, 300,
                                 "Couldn't understand the recording right now — please try again")
        data = result.model_dump()
        try:
            amount = float(data.get("amount")) if data.get("amount") not in (None, "") else None
        except (TypeError, ValueError):
            amount = None
        return {
            "counterparty_phone": data.get("counterparty_phone"),
            "counterparty_name": data.get("counterparty_name"),
            "amount": amount if amount and amount > 0 else None,
            "description": data.get("description"),
        }
    except AIUnavailable:
        if not allow_fallback:  # the eval runner wants to see the AI failure, not a regex result
            raise
        # Heuristic fallback when the NIM API is slow/unconfigured. Only
        # returns what is actually in the transcript — never invented
        # phone numbers, names or amounts (those would be logged against
        # a real stranger's number).
        phone_match = re.search(r"(\d{10})", transcript)
        amount_match = re.search(r"(?:for|rs\.?|rupees|cost|price|₹)\s*(\d+(?:\.\d{1,2})?)", transcript, re.I)
        if not amount_match:
            amount_match = re.search(r"(\d+(?:\.\d{1,2})?)\s*(?:rs|rupees|₹|only)", transcript, re.I)
        return {
            "counterparty_phone": phone_match.group(1) if phone_match else None,
            "counterparty_name": None,
            "amount": float(amount_match.group(1)) if amount_match else None,
            "description": transcript.strip() or None,
        }


async def parse_voice_prospect(transcript: str) -> dict:
    """Parses spoken merchant details ('Shop name is Sharma General Store in Kamal Market Dehradun phone number 9876543210')
    into structured onboarding fields via the Bedrock text model (BEDROCK_MODEL)."""
    try:
        result = await _complete("voice_prospect", "voice_prospect", transcript, schemas.ShopDetailsOut, 300,
                                 "Couldn't understand the recording right now — please try again")
        data = result.model_dump()
        for k in ["shop_name", "address", "phone_number", "gst_number"]:
            if data.get(k) in [None, "null", "None", "Not visible", "N/A", ""]:
                data[k] = None
        return data
    except AIUnavailable:
        pass

    # Fallback when offline / NIM times out: keep only what's really in the
    # transcript and leave the rest for the user to fill in.
    phone_match = re.search(r"(\d{10})", transcript)
    return {
        "shop_name": None,
        "address": None,
        "phone_number": phone_match.group(1) if phone_match else None,
        "gst_number": None,
    }
