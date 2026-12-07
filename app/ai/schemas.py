"""Shapes the model's JSON must have. Deliberately lenient about values
(the services still clean/clamp them) but strict about structure, so a
reply that is the wrong shape is repaired by a retry instead of silently
turning into an empty result."""
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _NeedsAKey(_Out):
    """Every field is optional (a recording may not mention a phone number),
    but a reply with NONE of the expected keys is the wrong format, not an
    empty result -- it must be repaired, not silently accepted."""

    @model_validator(mode="before")
    @classmethod
    def _at_least_one_key(cls, data):
        if isinstance(data, dict) and not any(k in data for k in cls.model_fields):
            raise ValueError(f"none of the expected keys ({', '.join(cls.model_fields)}) are present")
        return data


class VoiceOrderItem(_Out):
    requested_name: str
    quantity: Any = 1

    @model_validator(mode="before")
    @classmethod
    def _alt_names(cls, data):
        # Small models sometimes use "name"/"item"/"product" for the key.
        if isinstance(data, dict) and "requested_name" not in data:
            for alt in ("name", "item", "item_name", "product", "product_name"):
                if data.get(alt):
                    data = {**data, "requested_name": data[alt]}
                    break
        return data


class VoiceOrderOut(_Out):
    items: list[VoiceOrderItem]

    @model_validator(mode="before")
    @classmethod
    def _bare_list(cls, data):
        return {"items": data} if isinstance(data, list) else data


class VoiceLogOut(_NeedsAKey):
    amount: Any = None
    category: Any = None
    description: Any = None
    confidence: Any = None


class VoiceSaleOut(_NeedsAKey):
    counterparty_phone: Any = None
    counterparty_name: Any = None
    amount: Any = None
    description: Any = None


class ShopDetailsOut(_NeedsAKey):
    """Voice onboarding and banner scan share the same fields."""
    shop_name: Any = None
    address: Any = None
    phone_number: Any = None
    gst_number: Any = None
    confidence: Any = None


class LabelOut(_NeedsAKey):
    brand_name: Any = None
    product_name: Any = None
    net_weight: Any = None
    confidence: Any = None


class BillOut(_NeedsAKey):
    line_items: list[Any] = []
    total_amount: Any = None
    raw_text: Any = None
