"""Fixed-window rate limits stored in MongoDB (app.core.kv_store), so they
hold across restarts and across several workers.

Why these limits exist:
  * login codes: stop anyone from spamming a phone/inbox with codes,
    running up SMS costs, or mass-guessing codes from one address;
  * AI endpoints (Amazon Bedrock): every call costs money and some of them are
    reachable before login.

Limits are per phone number / per signed-in user where possible. Per-IP
limits are deliberately generous: mobile carriers in India put many
customers behind one shared IP (CGNAT)."""
import math

from fastapi import Depends, HTTPException, Request

from app.ai import context as ai_context
from app.api.deps import get_current_user
from app.core import kv_store
from app.core.config import settings
from app.models.user import User
from app.utils.time import utcnow


def client_ip(request: Request) -> str:
    if settings.TRUST_PROXY_HEADERS:
        # Behind ONE reverse proxy we run (e.g. nginx): it appends the real
        # client address as the LAST X-Forwarded-For entry. Earlier entries
        # come from the client and can be forged, so they're never used.
        forwarded = request.headers.get("x-forwarded-for", "")
        last = forwarded.split(",")[-1].strip()
        if last:
            return last
    return request.client.host if request.client else "unknown"


async def hit(key: str, limit: int, window_seconds: int, message: str) -> None:
    """Counts one request against `key`; raises 429 once over `limit`."""
    if not settings.RATE_LIMIT_ENABLED or limit <= 0:
        return
    count, window_end = await kv_store.incr(f"rl:{key}", ex=window_seconds)
    if count > limit:
        retry_after = max(1, math.ceil((window_end - utcnow()).total_seconds()))
        raise HTTPException(status_code=429, detail=message, headers={"Retry-After": str(retry_after)})


_AI_MESSAGE = "Too many AI requests. Please wait a few minutes and try again."


async def ai_limit_per_user(user: User = Depends(get_current_user)) -> None:
    """For signed-in AI endpoints. Reuses the request's resolved user."""
    ai_context.begin(user.id)
    await hit(f"ai:user:{user.id}", settings.AI_CALLS_PER_USER_PER_10MIN, 600, _AI_MESSAGE)


async def ai_limit_per_ip(request: Request) -> None:
    """For AI endpoints reachable before login (shop onboarding)."""
    ai_context.begin(None)
    await hit(f"ai:ip:{client_ip(request)}", settings.AI_CALLS_PER_IP_PER_10MIN, 600, _AI_MESSAGE)
