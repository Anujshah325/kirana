"""The shared AI layer: structured output with one repair retry, call
records, versioned prompts, and how voice orders keep their transcript.
A scripted fake replaces the Bedrock client, so nothing here is networked."""
import json
from types import SimpleNamespace

import pytest

from app.ai import client as ai_client
from app.ai import schemas, structured
from app.ai.prompts import load_prompt
from app.ai.structured import SPEECH_NOT_SET_UP, AIUnavailable, complete_json, mask_numbers
from app.core.config import settings
from app.models.ai_call import AICall
from app.models.order import Order
from app.services import speech_service
from app.services.speech_service import (
    parse_order_from_transcript, parse_voice_sale_log, transcribe_audio,
)
from app.services.vision_ai_service import extract_product_label
from tests.conftest import auth, register_and_login, tiny_png


class FakeNIM:
    """Scripted stand-in for the Bedrock client. Each script entry is the
    reply text (str) or an exception to raise."""

    def __init__(self, replies=(), transcript="2 packet Parle-G"):
        self.replies = list(replies)
        self.transcript = transcript
        self.chat_calls: list[dict] = []
        self.audio_calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._chat))
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self._transcribe))

    async def _chat(self, **kwargs):
        self.chat_calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
        )

    async def _transcribe(self, **kwargs):
        self.audio_calls.append(kwargs)
        if isinstance(self.transcript, Exception):
            raise self.transcript
        return SimpleNamespace(text=self.transcript)


@pytest.fixture
def nim(monkeypatch):
    """Fakes the Bedrock client. Bedrock has no speech model, so the
    `transcript` stands in for a speech service added later: it lets the
    API tests cover what happens after speech-to-text."""
    def install(*replies, transcript="2 packet Parle-G"):
        fake = FakeNIM(replies, transcript)
        monkeypatch.setattr(ai_client, "get_client", lambda: fake)

        async def fake_speech(audio_bytes, filename, fail_message):
            fake.audio_calls.append({"filename": filename})
            ok = not isinstance(fake.transcript, Exception)
            await structured._record(
                feature="transcribe", model="fake-speech", prompt_version=None,
                input_ref=structured.bytes_ref(audio_bytes), raw_output=fake.transcript if ok else None,
                parsed_output=None, parse_ok=ok, error=None if ok else str(fake.transcript), latency_ms=1,
            )
            if not ok:
                raise AIUnavailable(fail_message, cause=str(fake.transcript))
            return fake.transcript
        monkeypatch.setattr(speech_service, "transcribe", fake_speech)
        return fake
    return install


ORDER_JSON = json.dumps({"items": [{"requested_name": "Parle-G", "quantity": 2}]})


# ---------- prompts ----------

def test_prompts_load_with_version_and_render():
    prompt = load_prompt("voice_order")
    assert prompt.id == "voice_order.v1"
    rendered = prompt.render(transcript="do packet Parle-G")
    assert '"do packet Parle-G"' in rendered and "$transcript" not in rendered
    assert '{"items"' in rendered  # the JSON example braces survive


@pytest.mark.parametrize("name", ["voice_order", "voice_log", "voice_sale", "voice_prospect",
                                  "label", "banner", "banner_system", "bill"])
def test_every_prompt_file_exists(name):
    assert load_prompt(name).text.strip()


def test_phone_numbers_are_masked_before_storage():
    assert mask_numbers("Rahul 9876543210 bought milk") == "Rahul ******3210 bought milk"
    assert mask_numbers(None) is None


# ---------- structured output ----------

async def test_valid_reply_is_parsed_and_recorded(nim):
    fake = nim(ORDER_JSON)
    items = await parse_order_from_transcript("2 packet Parle-G")
    assert items == [{"requested_name": "Parle-G", "quantity": 2}]
    call = fake.chat_calls[0]
    assert call["temperature"] == 0.0 and call["model"] == settings.BEDROCK_MODEL

    rows = await AICall.find().to_list()
    assert len(rows) == 1
    row = rows[0]
    assert (row.feature, row.prompt_version, row.parse_ok, row.retries) == ("voice_order", "voice_order.v1", True, 0)
    assert (row.tokens_in, row.tokens_out) == (11, 7)
    assert row.parsed_output == {"items": [{"requested_name": "Parle-G", "quantity": 2}]}
    assert row.latency_ms >= 0 and row.error is None


async def test_invalid_reply_is_repaired_with_one_retry(nim):
    fake = nim("Sure! here you go: not json at all", ORDER_JSON)
    assert await parse_order_from_transcript("2 packet Parle-G")
    assert len(fake.chat_calls) == 2
    repair = fake.chat_calls[1]["messages"]
    assert repair[-2] == {"role": "assistant", "content": "Sure! here you go: not json at all"}
    assert "ONLY the corrected JSON" in repair[-1]["content"]
    row = await AICall.find_one()
    assert row.parse_ok is True and row.retries == 1 and row.tokens_in == 22


async def test_wrong_shape_counts_as_invalid(nim):
    fake = nim(json.dumps({"items": "none"}), ORDER_JSON)
    assert await parse_order_from_transcript("x")
    assert len(fake.chat_calls) == 2


async def test_gives_up_after_one_repair(nim):
    fake = nim("nope", "still nope")
    with pytest.raises(AIUnavailable) as exc:
        await parse_order_from_transcript("2 packet Parle-G")
    assert exc.value.status_code == 502 and len(fake.chat_calls) == 2
    row = await AICall.find_one()
    assert row.parse_ok is False and row.retries == 1 and "invalid output" in row.error


async def test_provider_error_is_recorded_and_not_retried_by_us(nim):
    fake = nim(TimeoutError("timed out"))
    with pytest.raises(AIUnavailable):
        await parse_order_from_transcript("x")
    assert len(fake.chat_calls) == 1  # network retries belong to the SDK
    assert "TimeoutError" in (await AICall.find_one()).error


async def test_unconfigured_key_is_recorded_as_a_failure():
    with pytest.raises(AIUnavailable):
        await parse_order_from_transcript("x")  # AWS_BEARER_TOKEN_BEDROCK is blank in tests
    assert "not configured" in (await AICall.find_one()).error


async def test_call_logging_can_be_switched_off(nim, monkeypatch):
    monkeypatch.setattr(settings, "AI_CALL_LOGGING", False)
    nim(ORDER_JSON)
    assert await parse_order_from_transcript("x")
    assert await AICall.find().count() == 0


async def test_logging_failure_never_breaks_the_feature(nim, monkeypatch):
    nim(ORDER_JSON)

    async def broken_insert(self, *a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(AICall, "insert", broken_insert)
    assert await parse_order_from_transcript("x")


async def test_transcript_phone_numbers_are_masked_in_the_record(nim):
    nim(json.dumps({"counterparty_phone": "9876543210", "counterparty_name": "Rahul", "amount": 450,
                    "description": "groceries"}))
    parsed = await parse_voice_sale_log("Rahul 9876543210 bought groceries for 450 rupees")
    assert parsed["counterparty_phone"] == "9876543210" and parsed["amount"] == 450.0
    row = await AICall.find_one()
    assert "9876543210" not in json.dumps(row.input_ref) and "******3210" in row.input_ref["transcript"]


async def test_voice_sale_falls_back_to_regex_when_ai_is_down(nim):
    nim("garbage", "garbage")
    parsed = await parse_voice_sale_log("Rahul 9876543210 bought groceries for 450 rupees")
    assert parsed["counterparty_phone"] == "9876543210" and parsed["amount"] == 450.0
    assert parsed["counterparty_name"] is None


@pytest.mark.parametrize("reply", [
    '```json\n{"items":[{"requested_name":"sugar","quantity":1}]}\n```',
    '[{"requested_name":"sugar","quantity":1}]',                      # bare list
    '{"items":[{"name":"sugar","quantity":1}]}',                      # wrong key name
    'Here is the order: {"items":[{"requested_name":"sugar"}]} done',  # chatter around it
])
async def test_tolerated_reply_shapes_for_voice_orders(nim, reply):
    nim(reply)
    items = await parse_order_from_transcript("1 kg sugar")
    assert items[0]["requested_name"] == "sugar"


async def test_text_calls_use_the_bedrock_model_and_no_provider_extras(nim):
    fake = nim(ORDER_JSON)
    await parse_order_from_transcript("x")
    call = fake.chat_calls[0]
    assert call["model"] == settings.BEDROCK_MODEL == "nvidia.nemotron-super-3-120b"
    assert "extra_body" not in call  # no NVIDIA-only options sent to Bedrock


async def test_image_calls_use_the_vision_model(nim):
    fake = nim(json.dumps({"product_name": "Salt", "confidence": 0.8}))
    await extract_product_label(tiny_png(), "image/png")
    assert fake.chat_calls[0]["model"] == settings.VISION_MODEL == "moonshotai.kimi-k2.5"


async def test_voice_upload_is_refused_clearly_and_only_a_hash_is_kept():
    # Bedrock has no speech model: no made-up transcript, a clear message instead.
    with pytest.raises(AIUnavailable) as err:
        await transcribe_audio(b"RIFF....fake-audio", "audio.webm")
    assert err.value.status_code == 502 and err.value.detail == SPEECH_NOT_SET_UP
    row = await AICall.find_one()
    assert row.feature == "transcribe" and row.parse_ok is False and row.model == "none"
    assert row.input_ref["bytes"] == 18 and len(row.input_ref["sha256"]) == 64 and row.input_ref["ext"] == "webm"
    assert "fake-audio" not in json.dumps(row.input_ref)


def test_bedrock_client_uses_the_key_and_region(monkeypatch):
    monkeypatch.setattr(ai_client, "_client", None)
    monkeypatch.setattr(settings, "AWS_BEARER_TOKEN_BEDROCK", "")
    with pytest.raises(RuntimeError, match="AWS_BEARER_TOKEN_BEDROCK"):
        ai_client.get_client()
    monkeypatch.setattr(settings, "AWS_BEARER_TOKEN_BEDROCK", "test-key-not-real")
    monkeypatch.setattr(settings, "AWS_REGION", "ap-south-1")
    monkeypatch.setattr(settings, "BEDROCK_BASE_URL", "")
    first = ai_client.get_client()
    assert str(first.base_url).rstrip("/") == "https://bedrock-runtime.ap-south-1.amazonaws.com/openai/v1"
    assert first.api_key == "test-key-not-real" and ai_client.get_client() is first
    monkeypatch.setattr(settings, "AWS_REGION", "us-east-1")  # region change -> new client
    second = ai_client.get_client()
    assert second is not first and "us-east-1" in str(second.base_url)
    monkeypatch.setattr(settings, "AWS_BEARER_TOKEN_BEDROCK", "rotated-key")  # rotated key -> new client
    assert ai_client.get_client().api_key == "rotated-key"


def test_only_bedrock_is_accepted_as_provider():
    from pydantic import ValidationError
    from app.core.config import Settings
    with pytest.raises(ValidationError):
        Settings(LLM_PROVIDER="nvidia", DEBUG=True, _env_file=None)
    assert Settings(LLM_PROVIDER="bedrock", DEBUG=True, _env_file=None).LLM_PROVIDER == "bedrock"


async def test_speech_service_failure_is_a_502_never_made_up_text(nim):
    nim(transcript=ConnectionError("down"))
    with pytest.raises(AIUnavailable):
        await transcribe_audio(b"x", "audio.wav")
    assert (await AICall.find_one()).parse_ok is False


async def test_label_scan_reads_image_and_records_a_hash(nim):
    fake = nim(json.dumps({"brand_name": "Parle", "product_name": "Parle-G", "net_weight": "100 g",
                           "confidence": 0.9}))
    result = await extract_product_label(tiny_png(), "image/png")
    assert result["product_name"] == "Parle-G" and result["confidence"] == 0.9
    content = fake.chat_calls[0]["messages"][0]["content"]
    assert content[0]["type"] == "image_url" and fake.chat_calls[0]["temperature"] == 0.1
    row = await AICall.find_one()
    assert (row.feature, row.prompt_version) == ("label_scan", "label.v1")
    assert len(row.input_ref["sha256"]) == 64 and "base64" not in json.dumps(row.input_ref)


async def test_schema_alias_and_strictness():
    assert schemas.VoiceOrderOut.model_validate([{"item": "atta", "quantity": "5"}]).items[0].requested_name == "atta"
    with pytest.raises(ValueError):
        schemas.VoiceOrderOut.model_validate({"items": [{"quantity": 1}]})  # no name at all
    with pytest.raises(ValueError):
        schemas.LabelOut.model_validate([1, 2])  # a list is not an object
    with pytest.raises(ValueError):
        schemas.VoiceSaleOut.model_validate({"foo": "bar"})  # none of the expected keys: wrong format
    assert schemas.VoiceSaleOut.model_validate({"amount": None}).amount is None  # explicit nulls are fine


# ---------- through the API ----------

async def _voice_order(client, token, shop_id):
    return await client.post(
        "/api/v1/orders/voice", data={"shop_id": shop_id},
        files={"audio": ("note.webm", b"fake-audio", "audio/webm")}, headers=auth(token),
    )


async def test_voice_order_keeps_transcript_and_ai_call_id(client, nim, seller_shop):
    nim(ORDER_JSON, transcript="do packet Parle-G")
    buyer = await register_and_login(client, "+919000000501", "buyer")
    response = await _voice_order(client, buyer, seller_shop["id"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["transcript"] == "do packet Parle-G"
    assert body["items"][0]["requested_name"] == "Parle-G"

    parse_call = await AICall.find_one(AICall.feature == "voice_order")
    assert body["ai_call_id"] == str(parse_call.id)
    stored = await Order.find_one()
    assert stored.ai_call_id == parse_call.id and stored.transcript == "do packet Parle-G"
    # both model calls are attributed to the buyer
    users = {c.user_id for c in await AICall.find().to_list()}
    assert len(await AICall.find().to_list()) == 2 and len(users) == 1 and None not in users


async def test_ai_context_does_not_leak_between_requests(client, nim, seller_shop):
    nim(ORDER_JSON, ORDER_JSON, transcript="one packet salt")
    buyer = await register_and_login(client, "+919000000502", "buyer")
    first = (await _voice_order(client, buyer, seller_shop["id"])).json()
    second = (await _voice_order(client, buyer, seller_shop["id"])).json()
    assert first["ai_call_id"] != second["ai_call_id"]


async def test_typed_orders_have_no_ai_fields(client, seller_shop):
    buyer = await register_and_login(client, "+919000000503", "buyer")
    response = await client.post(
        "/api/v1/orders", json={"shop_id": seller_shop["id"], "items": [{"requested_name": "salt", "quantity": 1}]},
        headers=auth(buyer),
    )
    assert response.status_code == 200, response.text
    assert response.json()["transcript"] is None and response.json()["ai_call_id"] is None


async def test_label_scan_endpoint_returns_ai_call_id(client, nim):
    nim(json.dumps({"brand_name": None, "product_name": "Salt", "net_weight": "1 kg", "confidence": 0.8}))
    response = await client.post(
        "/api/v1/catalog/extract", files={"image": ("l.png", tiny_png(), "image/png")},
    )
    assert response.status_code == 200, response.text
    call = await AICall.find_one(AICall.feature == "label_scan")
    assert response.json()["ai_call_id"] == str(call.id) and call.user_id is None  # pre-login


async def test_voice_expense_endpoint_returns_ai_call_id(client, nim):
    nim(json.dumps({"amount": 120, "category": "groceries", "description": "vegetables", "confidence": 0.9}),
        transcript="bought vegetables for 120 rupees")
    token = await register_and_login(client, "+919000000504", "buyer")
    response = await client.post(
        "/api/v1/fallbacks/voice-log", files={"audio": ("n.webm", b"fake-audio", "audio/webm")}, headers=auth(token),
    )
    assert response.status_code == 200, response.text
    call = await AICall.find_one(AICall.feature == "voice_log")
    assert response.json()["amount"] == 120 and response.json()["ai_call_id"] == str(call.id)


async def test_failed_voice_order_still_returns_502_and_creates_no_order(client, seller_shop):
    buyer = await register_and_login(client, "+919000000505", "buyer")
    response = await _voice_order(client, buyer, seller_shop["id"])
    assert response.status_code == 502
    assert response.json()["detail"] == SPEECH_NOT_SET_UP
    assert await Order.find().count() == 0
    assert (await AICall.find_one(AICall.feature == "transcribe")).parse_ok is False
