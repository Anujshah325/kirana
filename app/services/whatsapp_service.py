import httpx
from app.core.config import settings


async def send_shadow_ledger_invite(phone_number: str, initiator_name: str, amount: float) -> dict:
    """Module 7 Fallback C: sends a pre-approved WhatsApp template message.

    IMPORTANT (compliance): Meta requires either an approved 'utility'
    template or prior opt-in from the recipient. A freeform message like
    'X logged a purchase with you' cannot be sent cold to an arbitrary
    number. The template name/params below assume a template already
    approved in Meta Business Manager (e.g. 'shadow_ledger_invite') —
    get this reviewed with your WhatsApp BSP before relying on this
    flow for growth."""
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            f"{settings.WHATSAPP_API_BASE_URL}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
            headers={"Authorization": f"Bearer {settings.WHATSAPP_API_TOKEN}"},
            json={
                "messaging_product": "whatsapp",
                "to": phone_number,
                "type": "template",
                "template": {
                    "name": "shadow_ledger_invite",
                    "language": {"code": "en"},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [
                                {"type": "text", "text": initiator_name},
                                {"type": "text", "text": f"{amount:.2f}"},
                            ],
                        }
                    ],
                },
            },
        )
        response.raise_for_status()
        return response.json()
