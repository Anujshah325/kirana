from app.services.whatsapp_service import send_shadow_ledger_invite


async def send_shadow_invite_task(phone_number: str, initiator_name: str, amount: float):
    """Sends a WhatsApp Shadow Ledger invite.

    Previously a Celery task; now a plain async function that can be
    called directly or scheduled via FastAPI BackgroundTasks so a slow
    or failed Meta API call never blocks the buyer/seller's app.
    """
    await send_shadow_ledger_invite(phone_number, initiator_name, amount)
