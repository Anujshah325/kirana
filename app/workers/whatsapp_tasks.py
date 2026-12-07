from app.core.logging_config import get_logger
from app.services.whatsapp_service import send_shadow_ledger_invite

logger = get_logger(__name__)


async def send_shadow_invite_task(phone_number: str, initiator_name: str, amount: float) -> None:
    """Sends a WhatsApp Shadow Ledger invite. Scheduled via FastAPI
    BackgroundTasks so a slow or failed Meta API call never blocks the
    buyer/seller's app. Never raises."""
    try:
        await send_shadow_ledger_invite(phone_number, initiator_name, amount)
    except Exception:  # noqa: BLE001 -- background task: log, never propagate
        logger.exception("Shadow-ledger invite task failed for %s", phone_number)
