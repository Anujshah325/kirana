from openai import AsyncOpenAI

from app.core.config import settings

# One NVIDIA NIM client for every AI feature. Created lazily so a
# rotated NVIDIA_API_KEY is picked up without a restart.
_client: AsyncOpenAI | None = None


def get_client() -> AsyncOpenAI:
    global _client
    if not settings.NVIDIA_API_KEY:
        raise RuntimeError("NVIDIA_API_KEY is not configured")
    if _client is None or _client.api_key != settings.NVIDIA_API_KEY:
        _client = AsyncOpenAI(
            base_url=settings.NVIDIA_BASE_URL,
            api_key=settings.NVIDIA_API_KEY,
            # The SDK itself retries timeouts, 429 and 5xx with backoff.
            max_retries=settings.NVIDIA_MAX_RETRIES,
        )
    return _client
