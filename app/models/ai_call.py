import uuid
from datetime import datetime
from typing import Any

from beanie import Document
from pydantic import Field
from pymongo import ASCENDING, IndexModel

from app.utils.time import utcnow

# Fixed (not a setting): changing a TTL index's lifetime later makes
# MongoDB reject the index at startup until it is dropped by hand.
AI_CALL_RETENTION_DAYS = 90


class AICall(Document):
    """One call to an AI model, kept for debugging, cost/latency numbers,
    and (later) linking a user's correction to what the AI said.

    Never holds raw audio or images: those are referenced by hash and size.
    Text inputs (transcripts) are truncated and 10-digit numbers masked.
    Rows expire after AI_CALL_RETENTION_DAYS."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    feature: str                      # voice_order, label_scan, ...
    user_id: uuid.UUID | None = None
    model: str
    prompt_version: str | None = None  # e.g. "voice_order.v1"
    input_ref: dict[str, Any] = Field(default_factory=dict)
    raw_output: str | None = None
    parsed_output: Any = None
    parse_ok: bool = False
    retries: int = 0                  # repair re-asks after invalid output
    error: str | None = None
    latency_ms: int = 0
    tokens_in: int | None = None
    tokens_out: int | None = None
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "ai_calls"
        indexes = [
            IndexModel([("created_at", ASCENDING)], expireAfterSeconds=AI_CALL_RETENTION_DAYS * 86400,
                       name="created_at_ttl"),
            IndexModel([("feature", ASCENDING), ("created_at", ASCENDING)], name="feature_created"),
        ]
