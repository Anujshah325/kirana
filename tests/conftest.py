import asyncio
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from mongomock_motor import AsyncMongoMockClient
import redis.asyncio as redis

from app.main import app as fastapi_app
from app.core.database import init_db
from app.core.config import settings
from app.models.user import User
from app.models.shop import Shop
from app.models.prospect import ShopProspect
from app.models.catalog import Product
from app.models.order import Order
from app.models.payment import Payment
from app.models.ledger import LedgerEntry
from app.models.shadow_ledger import PendingTransaction

mock_mongo = AsyncMongoMockClient()
mock_db = mock_mongo["smart_commerce_test"]
_orig_list_collection_names = mock_db.list_collection_names


async def _patched_list_collection_names(*args, **kwargs):
    kwargs.pop("authorizedCollections", None)
    kwargs.pop("nameOnly", None)
    return await _orig_list_collection_names(*args, **kwargs)


mock_db.list_collection_names = _patched_list_collection_names


@pytest_asyncio.fixture(autouse=True)
async def _init_and_clean_db():
    """Initializes Beanie with an in-memory MongoMock database and clears documents before each test."""
    await init_db(mock_database=mock_db, force_reload=True)
    for model in [User, Shop, ShopProspect, Product, Order, Payment, LedgerEntry, PendingTransaction]:
        await model.delete_all()
    yield


class MockRedis:
    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None, **kwargs):
        self.store[key] = str(value)
        return True

    async def delete(self, *keys):
        for k in keys:
            self.store.pop(k, None)
        return True

    async def aclose(self):
        pass

    async def close(self):
        pass


mock_redis_instance = MockRedis()


@pytest.fixture(autouse=True)
def mock_redis(monkeypatch):
    """Mocks Redis so integration tests run offline without a live Redis server."""
    import app.services.auth_service as auth_svc
    from app.workers.reconciliation_tasks import claim_pending_transactions_task
    from app.workers.whatsapp_tasks import send_shadow_invite_task

    monkeypatch.setattr(auth_svc, "redis_client", mock_redis_instance)
    monkeypatch.setattr(redis, "from_url", lambda *args, **kwargs: mock_redis_instance)
    monkeypatch.setattr(claim_pending_transactions_task, "delay", lambda *args, **kwargs: None)
    monkeypatch.setattr(send_shadow_invite_task, "delay", lambda *args, **kwargs: None)
    mock_redis_instance.store.clear()


@pytest_asyncio.fixture
async def db_session():
    """Deprecated fixture kept for interface compatibility."""
    yield None


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def register_and_login(client: AsyncClient, phone_number: str, role: str) -> str:
    """Helper function to register a user via OTP and retrieve an access token."""
    await client.post("/api/v1/auth/otp/request", json={"phone_number": phone_number, "role": role})
    r = redis.from_url(settings.REDIS_URL, decode_responses=True)
    otp = await r.get(f"otp:{phone_number}")
    response = await client.post("/api/v1/auth/otp/verify", json={"phone_number": phone_number, "otp": otp})
    return response.json()["access_token"]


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
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    return response.json()
