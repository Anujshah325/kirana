from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie
from app.core.config import settings
from app.models.user import User
from app.models.shop import Shop
from app.models.prospect import ShopProspect
from app.models.catalog import Product
from app.models.order import Order
from app.models.payment import Payment
from app.models.ledger import LedgerEntry
from app.models.shadow_ledger import PendingTransaction

client: AsyncIOMotorClient | None = None
is_initialized: bool = False


async def init_db(mock_database=None, force_reload: bool = False):
    global client, is_initialized
    if is_initialized and not force_reload:
        return

    if mock_database is not None:
        database = mock_database
    else:
        client_kwargs = {}
        if "mongodb+srv://" in settings.MONGODB_URL or "mongodb.net" in settings.MONGODB_URL:
            client_kwargs["tlsAllowInvalidCertificates"] = True
        client = AsyncIOMotorClient(settings.MONGODB_URL, **client_kwargs)
        database = client[settings.DATABASE_NAME]

    # Motor 3.x dynamic attribute routing returns an AsyncIOMotorDatabase for unknown
    # attributes like append_metadata instead of raising AttributeError, causing Beanie
    # to raise TypeError when attempting to invoke it. Patch with a no-op callable:
    if getattr(database, "client", None):
        try:
            database.client.append_metadata = lambda *args, **kwargs: None
        except Exception:
            pass

    await init_beanie(
        database=database,
        document_models=[
            User,
            Shop,
            ShopProspect,
            Product,
            Order,
            Payment,
            LedgerEntry,
            PendingTransaction,
        ],
    )
    is_initialized = True


async def get_db_session():
    """Deprecated: Beanie models manage asynchronous collection sessions globally.
    Yields None for existing routes until fully cleaned."""
    yield None
