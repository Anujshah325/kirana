import io
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from mongomock_motor import AsyncMongoMockClient

from app.core.config import settings
from app.main import app as fastapi_app
from app.core.database import init_db
from app.models.user import User
from app.models.shop import Shop
from app.models.prospect import ShopProspect
from app.models.catalog import Product
from app.models.order import Order
from app.models.payment import Payment
from app.models.ledger import LedgerEntry
from app.models.shadow_ledger import PendingTransaction
from app.models.kv import KVEntry
from app.models.ai_call import AICall

mock_mongo = AsyncMongoMockClient()
mock_db = mock_mongo["smart_commerce_test"]
_orig_list_collection_names = mock_db.list_collection_names


async def _patched_list_collection_names(*args, **kwargs):
    kwargs.pop("authorizedCollections", None)
    kwargs.pop("nameOnly", None)
    return await _orig_list_collection_names(*args, **kwargs)


mock_db.list_collection_names = _patched_list_collection_names


@pytest.fixture(autouse=True)
def _offline_settings(monkeypatch, tmp_path):
    """Never talk to a real SMS/email/AI/WhatsApp/S3/Firebase service from
    tests, whatever .env contains. DEBUG=True makes OTP delivery fall back
    to logging, so tests read the code straight from the OTP store."""
    overrides = {
        "DEBUG": True,
        "FAST2SMS_API_KEY": "",
        "SMTP_USER": "",
        "SMTP_PASSWORD": "",
        "AWS_BEARER_TOKEN_BEDROCK": "",
        "WHATSAPP_API_TOKEN": "",
        "WHATSAPP_PHONE_NUMBER_ID": "",
        "AWS_ACCESS_KEY_ID": "",
        "AWS_SECRET_ACCESS_KEY": "",
        "FIREBASE_CREDENTIALS_PATH": "",
        "RAZORPAY_WEBHOOK_SECRET": "test-webhook-secret",
        "MEDIA_ROOT": str(tmp_path / "media"),
        # Most tests cover both delivery channels; tests/test_otp_delivery.py
        # covers the email-only mode (the default).
        "OTP_DELIVERY": "email_or_sms",
    }
    for key, value in overrides.items():
        monkeypatch.setattr(settings, key, value)


@pytest_asyncio.fixture(autouse=True)
async def _init_and_clean_db():
    """Initializes Beanie with an in-memory MongoMock database and clears
    documents (including login codes and rate-limit counters) before each test."""
    await init_db(mock_database=mock_db, force_reload=True)
    for model in [User, Shop, ShopProspect, Product, Order, Payment, LedgerEntry, PendingTransaction, KVEntry, AICall]:
        await model.delete_all()
    yield


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def get_stored_otp(phone_number: str) -> str | None:
    """The live login code (stored encrypted, so read through the service)."""
    from app.services.auth_service import current_code
    from app.utils.validators import normalize_phone
    live = await current_code(normalize_phone(phone_number))
    return live[0] if live else None


async def clear_otp_cooldown(phone_number: str) -> None:
    """Skip the resend wait (it is per number and IP) for every IP."""
    from app.core import kv_store
    await kv_store.delete_prefix(f"otp_cooldown:{phone_number}:")


async def register_and_login(client: AsyncClient, phone_number: str, role: str) -> str:
    """Registers a user via OTP and returns an access token."""
    response = await client.post("/api/v1/auth/otp/request", json={"phone_number": phone_number, "role": role})
    assert response.status_code == 200, response.text
    otp = await get_stored_otp(phone_number)
    assert otp, "OTP was not stored"
    response = await client.post("/api/v1/auth/otp/verify", json={"phone_number": phone_number, "otp": otp})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def tiny_png() -> bytes:
    """A real, valid 1x1 PNG (uploads are verified with Pillow)."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1, 1), (255, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


@pytest_asyncio.fixture
async def seller_token(client):
    return await register_and_login(client, "+919000000010", "seller")


@pytest_asyncio.fixture
async def buyer_token(client):
    return await register_and_login(client, "+919000000011", "buyer")


@pytest_asyncio.fixture
async def seller_shop(client, seller_token):
    response = await client.post(
        "/api/v1/shops",
        json={"shop_name": "Test Store", "address": "Test Road", "category": "grocery"},
        headers=auth(seller_token),
    )
    assert response.status_code == 200, response.text
    return response.json()
