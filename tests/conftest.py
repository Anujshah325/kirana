import asyncio
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import text
from sqlalchemy.pool import NullPool
import redis.asyncio as redis

from app.main import app as fastapi_app
from app.core.database import Base, get_db_session
from app.core.config import settings
from app.api.deps import get_db
import app.models  # noqa: F401 -- registers every model on Base.metadata

TEST_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/smart_commerce_test"

test_engine = create_async_engine(TEST_DATABASE_URL, future=True, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(bind=test_engine, expire_on_commit=False)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _create_schema():
    """Creates every table once for the whole test session, creating the DB first if missing."""
    default_engine = create_async_engine("postgresql+asyncpg://postgres:postgres@localhost:5432/postgres", isolation_level="AUTOCOMMIT")
    try:
        async with default_engine.connect() as conn:
            res = await conn.execute(text("SELECT 1 FROM pg_database WHERE datname='smart_commerce_test'"))
            if not res.scalar():
                await conn.execute(text("CREATE DATABASE smart_commerce_test"))
    except Exception:
        pass
    finally:
        await default_engine.dispose()

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables():
    """Truncates every table before each test so tests don't leak
    state into each other, without paying the cost of recreating the
    schema every time."""
    async with test_engine.begin() as conn:
        table_names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))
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
    monkeypatch.setattr(auth_svc, "redis_client", mock_redis_instance)
    monkeypatch.setattr(redis, "from_url", lambda *args, **kwargs: mock_redis_instance)
    mock_redis_instance.store.clear()


@pytest_asyncio.fixture
async def db_session():
    async with TestSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session):
    async def _override_get_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    fastapi_app.dependency_overrides.clear()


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
