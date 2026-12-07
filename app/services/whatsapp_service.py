import httpx
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def is_whatsapp_configured() -> bool:
    return bool(settings.WHATSAPP_API_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID)


async def send_shadow_ledger_invite(phone_number: str, initiator_name: str, amount: float) -> bool:
    """Module 7 Fallback C: sends a pre-approved WhatsApp template message.
    Returns True if Meta accepted it. Never raises: an invite is a
    best-effort side effect and must not break logging the sale.

    IMPORTANT (compliance): Meta requires either an approved 'utility'
    template or prior opt-in from the recipient. A freeform message like
    'X logged a purchase with you' cannot be sent cold to an arbitrary
    number. The template name/params below assume a template already
    approved in Meta Business Manager (e.g. 'shadow_ledger_invite') —
    get this reviewed with your WhatsApp BSP before relying on this
    flow for growth."""
    if not is_whatsapp_configured():
        logger.info("WhatsApp not configured -- skipping shadow-ledger invite to %s", phone_number)
        return False

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{settings.WHATSAPP_API_BASE_URL}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
                headers={"Authorization": f"Bearer {settings.WHATSAPP_API_TOKEN}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": phone_number.lstrip("+"),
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
            return True
    except httpx.HTTPStatusError as exc:
        logger.error(
            "WhatsApp invite to %s rejected: status=%s body=%s",
            phone_number, exc.response.status_code, exc.response.text[:500],
        )
    except Exception as exc:  # noqa: BLE001 -- network errors etc.; log and move on
        logger.error("WhatsApp invite to %s failed: %s", phone_number, exc)
    return False
