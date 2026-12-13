from openai import AsyncOpenAI

from app.core.config import settings

# One Amazon Bedrock client for every AI feature, using Bedrock's
# OpenAI-compatible endpoint and a Bedrock API key. Created lazily so a
# rotated key or a changed region is picked up without a restart.
_client: AsyncOpenAI | None = None


def get_client() -> AsyncOpenAI:
    global _client
    if not settings.AWS_BEARER_TOKEN_BEDROCK:
        raise RuntimeError("AWS_BEARER_TOKEN_BEDROCK is not configured")
    base_url = settings.bedrock_base_url()
    if (
        _client is None
        or _client.api_key != settings.AWS_BEARER_TOKEN_BEDROCK
        or str(_client.base_url).rstrip("/") != base_url.rstrip("/")
    ):
        _client = AsyncOpenAI(
            base_url=base_url,
            api_key=settings.AWS_BEARER_TOKEN_BEDROCK,
            # The SDK itself retries timeouts, 429 and 5xx with backoff.
            max_retries=settings.AI_MAX_RETRIES,
        )
    return _client
