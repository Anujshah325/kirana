import asyncio
from app.workers.celery_app import celery_app
from app.services.whatsapp_service import send_shadow_ledger_invite


@celery_app.task(name="whatsapp.send_shadow_invite", max_retries=3, default_retry_delay=30)
def send_shadow_invite_task(phone_number: str, initiator_name: str, amount: float):
    """Runs the WhatsApp send off the request/response cycle so a slow
    or failed Meta API call never blocks the buyer/seller's app."""
    asyncio.run(send_shadow_ledger_invite(phone_number, initiator_name, amount))
