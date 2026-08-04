from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "smart_commerce",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
)


# NOTE: autodiscover_tasks() only looks for a module literally named
# `tasks.py` inside each listed package. Our task modules are named
# `whatsapp_tasks.py` / `reconciliation_tasks.py`, so autodiscover
# silently finds nothing and the worker rejects every task as
# "unregistered". Importing them explicitly registers them on this
# Celery app instance.
from app.workers import whatsapp_tasks, reconciliation_tasks  # noqa: E402,F401
