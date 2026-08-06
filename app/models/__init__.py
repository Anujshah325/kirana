# Export every Beanie document model here for clean application import
# and registration in app/core/database.py and pytest fixtures.
from app.models.user import User
from app.models.shop import Shop
from app.models.catalog import Product
from app.models.order import Order, OrderItem
from app.models.payment import Payment
from app.models.ledger import LedgerEntry
from app.models.shadow_ledger import PendingTransaction
from app.models.prospect import ShopProspect

__all__ = [
    "User", "Shop", "Product", "Order", "OrderItem",
    "Payment", "LedgerEntry", "PendingTransaction", "ShopProspect",
]
