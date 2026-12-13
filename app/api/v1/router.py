from fastapi import APIRouter
from app.api.v1 import (
    auth, users, shops, catalog, orders, billing,
    payments, ledger, fallbacks, shadow_ledger, notifications, prospects, admin,
)

api_router = APIRouter()

api_router.include_router(prospects.router, prefix="/prospects", tags=["Prospects"])
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(shops.router, prefix="/shops", tags=["Shops"])
api_router.include_router(catalog.router, prefix="/catalog", tags=["Catalog"])
api_router.include_router(orders.router, prefix="/orders", tags=["Orders"])
api_router.include_router(billing.router, prefix="/orders", tags=["Billing"])
api_router.include_router(payments.router, prefix="/payments", tags=["Payments"])
api_router.include_router(ledger.router, prefix="/ledger", tags=["Ledger"])
api_router.include_router(fallbacks.router, prefix="/fallbacks", tags=["Fallbacks"])
api_router.include_router(shadow_ledger.router, prefix="/shadow-ledger", tags=["Shadow Ledger"])
api_router.include_router(notifications.router, tags=["Notifications"])
api_router.include_router(admin.router, prefix="/admin", tags=["Admin"])

