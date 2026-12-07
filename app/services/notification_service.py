import asyncio
import firebase_admin
from firebase_admin import credentials, messaging
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

_firebase_app: firebase_admin.App | None = None
_firebase_init_attempted = False


def _get_firebase_app() -> firebase_admin.App | None:
    """Lazily initializes the Firebase Admin SDK on first use.
    Returns None if no credentials are configured, so callers can fall
    back to a no-op instead of crashing (useful for local dev before
    you've set up a Firebase project)."""
    global _firebase_app, _firebase_init_attempted
    if _firebase_init_attempted:
        return _firebase_app

    _firebase_init_attempted = True
    if not settings.FIREBASE_CREDENTIALS_PATH:
        return None

    try:
        cred = credentials.Certificate(settings.FIREBASE_CREDENTIALS_PATH)
        _firebase_app = firebase_admin.initialize_app(cred)
    except Exception as exc:  # noqa: BLE001 -- bad path/JSON: disable push, don't break billing
        logger.error("Firebase init failed (%s) -- push notifications disabled", exc)
        _firebase_app = None
    return _firebase_app


async def send_push_notification(device_token: str | None, title: str, body: str,
                                  data: dict | None = None) -> bool:
    """Module 8: sends an FCM push notification (order alerts, bill-ready
    notices, payment confirmations). `firebase_admin.messaging.send()`
    is a blocking call, so it's offloaded to a thread to avoid stalling
    the event loop.

    Dev fallback: with no `device_token` (user hasn't registered one
    yet via PATCH /users/me) or no Firebase credentials configured,
    this just logs and returns True rather than failing the caller's
    request — a missing push notification shouldn't block billing or
    order flows."""
    if not device_token:
        logger.info("No device_token on file -- skipping push: %s / %s", title, body)
        return True

    app = _get_firebase_app()
    if app is None:
        logger.info("Firebase not configured -- would push to %s: %s / %s", device_token, title, body)
        return True

    message = messaging.Message(
        notification=messaging.Notification(title=title, body=body),
        data={k: str(v) for k, v in (data or {}).items()},
        token=device_token,
    )

    try:
        await asyncio.to_thread(messaging.send, message, app=app)
        return True
    except Exception as exc:  # noqa: BLE001 -- FCM raises several exception types; log & degrade gracefully
        logger.error("FCM push failed for token %s: %s", device_token, exc)
        return False
