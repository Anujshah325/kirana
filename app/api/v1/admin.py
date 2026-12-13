"""Admin dashboard API: a platform-wide view of shops, users and orders,
plus the management actions (pause a shop, block an account, cancel a
stuck order). Every route requires an admin account (get_current_admin).

Totals are computed in the database (aggregate) and only for the rows on
the current page, so lists stay fast as the platform grows."""
import re
import uuid
from datetime import datetime, timedelta

from beanie.odm.utils.encoder import Encoder
from beanie.operators import In, Or, RegEx
from bson import Binary
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import get_current_admin
from app.models.catalog import Product
from app.models.order import Order, OrderSource, OrderStatus
from app.models.shop import Shop
from app.models.user import User, UserRole
from app.schemas.order import OrderItemRead
from app.services.order_service import cancel_order
from app.utils.time import utcnow
from app.websockets.order_socket import manager

router = APIRouter(dependencies=[Depends(get_current_admin)])

OPEN_STATUSES = [OrderStatus.PENDING.value, OrderStatus.FULFILLING.value, OrderStatus.BILLED.value]
IST_OFFSET = timedelta(hours=5, minutes=30)


# ---------- response shapes ----------

class AdminOwner(BaseModel):
    id: uuid.UUID
    name: str | None
    phone_number: str
    is_blocked: bool


class AdminShopRow(BaseModel):
    id: uuid.UUID
    shop_name: str
    address: str | None
    category: str | None
    is_active: bool
    created_at: datetime
    owner: AdminOwner | None
    product_count: int
    order_count: int
    open_orders: int
    sales_total: float


class AdminShopList(BaseModel):
    items: list[AdminShopRow]
    total: int
    has_more: bool


class AdminOrderRow(BaseModel):
    id: uuid.UUID
    shop_id: uuid.UUID
    shop_name: str | None
    buyer_id: uuid.UUID
    buyer_name: str | None
    buyer_phone: str | None
    status: OrderStatus
    source: OrderSource
    total_amount: float | None
    item_count: int
    created_at: datetime


class AdminOrderList(BaseModel):
    items: list[AdminOrderRow]
    total: int
    has_more: bool


class AdminOrderDetail(AdminOrderRow):
    items: list[OrderItemRead]
    shop_owner_phone: str | None
    transcript: str | None


class AdminShopDetail(AdminShopRow):
    gst_number: str | None
    qr_token: str
    recent_orders: list[AdminOrderRow]


class AdminUserShop(BaseModel):
    id: uuid.UUID
    shop_name: str
    is_active: bool


class AdminUserRow(BaseModel):
    id: uuid.UUID
    name: str | None
    phone_number: str
    email: str | None
    role: UserRole
    is_verified: bool
    is_blocked: bool
    created_at: datetime
    order_count: int | None = None   # customers
    spent: float | None = None       # customers: total of paid orders
    shop: AdminUserShop | None = None  # shop owners


class AdminUserList(BaseModel):
    items: list[AdminUserRow]
    total: int
    has_more: bool


class AdminOverview(BaseModel):
    customers: int
    shop_owners: int
    blocked_users: int
    new_users_7d: int
    shops: int
    paused_shops: int
    orders: int
    orders_by_status: dict[str, int]
    sales_today: float
    sales_7d: float
    sales_30d: float
    sales_all_time: float
    recent_orders: list[AdminOrderRow]


class ShopStatusUpdate(BaseModel):
    is_active: bool


class UserBlockUpdate(BaseModel):
    is_blocked: bool


# ---------- helpers ----------

def _page(limit: int, offset: int) -> tuple[int, int]:
    return min(max(limit, 1), 100), max(offset, 0)


def _pattern(q: str | None) -> str | None:
    """User text as a literal (escaped) regex, so "+91" or "(" can't break
    the query or be used to run an expensive pattern."""
    q = (q or "").strip()[:100]
    return re.escape(q) if q else None


def _uuid(value) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if isinstance(value, Binary):
        return value.as_uuid()
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


async def _aggregate(model, query, group: dict) -> list[dict]:
    """$match (built from a Beanie query, so UUIDs are encoded the way
    Beanie stores them) + $group, run on the raw collection."""
    match = Encoder().encode(query.get_filter_query())
    cursor = model.get_pymongo_collection().aggregate([{"$match": match}, {"$group": group}])
    return await cursor.to_list(None)


def _paid_sum() -> dict:
    return {"$sum": {"$cond": [{"$eq": ["$status", OrderStatus.PAID.value]},
                               {"$ifNull": ["$total_amount", 0]}, 0]}}


async def _sales_since(since: datetime | None) -> float:
    conditions = [Order.status == OrderStatus.PAID]
    if since is not None:
        conditions.append(Order.created_at >= since)
    rows = await _aggregate(Order, Order.find(*conditions),
                            {"_id": None, "total": {"$sum": {"$ifNull": ["$total_amount", 0]}}})
    return round(float(rows[0]["total"]), 2) if rows else 0.0


async def _order_rows(orders: list[Order]) -> list[AdminOrderRow]:
    shop_ids = list({o.shop_id for o in orders})
    names = {s.id: s.shop_name for s in await Shop.find(In(Shop.id, shop_ids)).to_list()} if shop_ids else {}
    return [
        AdminOrderRow(
            id=o.id, shop_id=o.shop_id, shop_name=names.get(o.shop_id), buyer_id=o.buyer_id,
            buyer_name=o.buyer_name, buyer_phone=o.buyer_phone, status=o.status, source=o.source,
            total_amount=o.total_amount, item_count=sum(i.quantity for i in o.items), created_at=o.created_at,
        )
        for o in orders
    ]


async def _shop_rows(shops: list[Shop]) -> list[AdminShopRow]:
    if not shops:
        return []
    ids = [s.id for s in shops]
    owners = {u.id: u for u in await User.find(In(User.id, [s.owner_id for s in shops])).to_list()}
    stats = {
        _uuid(r["_id"]): r
        for r in await _aggregate(Order, Order.find(In(Order.shop_id, ids)), {
            "_id": "$shop_id",
            "orders": {"$sum": 1},
            "open": {"$sum": {"$cond": [{"$in": ["$status", OPEN_STATUSES]}, 1, 0]}},
            "paid": _paid_sum(),
        })
    }
    products = {
        _uuid(r["_id"]): r["n"]
        for r in await _aggregate(Product, Product.find(In(Product.shop_id, ids)), {"_id": "$shop_id", "n": {"$sum": 1}})
    }
    rows = []
    for s in shops:
        owner = owners.get(s.owner_id)
        st = stats.get(s.id, {})
        rows.append(AdminShopRow(
            id=s.id, shop_name=s.shop_name, address=s.address, category=s.category, is_active=s.is_active,
            created_at=s.created_at,
            owner=AdminOwner(id=owner.id, name=owner.name, phone_number=owner.phone_number,
                             is_blocked=owner.is_blocked) if owner else None,
            product_count=products.get(s.id, 0), order_count=st.get("orders", 0),
            open_orders=st.get("open", 0), sales_total=round(float(st.get("paid", 0) or 0), 2),
        ))
    return rows


async def _user_rows(users: list[User]) -> list[AdminUserRow]:
    buyer_ids = [u.id for u in users if u.role == UserRole.BUYER]
    seller_ids = [u.id for u in users if u.role == UserRole.SELLER]
    buyer_stats = {}
    if buyer_ids:
        buyer_stats = {
            _uuid(r["_id"]): r
            for r in await _aggregate(Order, Order.find(In(Order.buyer_id, buyer_ids)),
                                      {"_id": "$buyer_id", "orders": {"$sum": 1}, "paid": _paid_sum()})
        }
    shops = {s.owner_id: s for s in await Shop.find(In(Shop.owner_id, seller_ids)).to_list()} if seller_ids else {}
    rows = []
    for u in users:
        row = AdminUserRow(
            id=u.id, name=u.name, phone_number=u.phone_number, email=u.email, role=u.role,
            is_verified=u.is_verified, is_blocked=u.is_blocked, created_at=u.created_at,
        )
        if u.role == UserRole.BUYER:
            st = buyer_stats.get(u.id, {})
            row.order_count = st.get("orders", 0)
            row.spent = round(float(st.get("paid", 0) or 0), 2)
        elif u.role == UserRole.SELLER and u.id in shops:
            s = shops[u.id]
            row.shop = AdminUserShop(id=s.id, shop_name=s.shop_name, is_active=s.is_active)
        rows.append(row)
    return rows


async def _shop_detail(shop: Shop) -> AdminShopDetail:
    row = (await _shop_rows([shop]))[0]
    recent = await Order.find(Order.shop_id == shop.id).sort("-created_at").limit(10).to_list()
    return AdminShopDetail(**row.model_dump(), gst_number=shop.gst_number, qr_token=shop.qr_token,
                           recent_orders=await _order_rows(recent))


async def _get_shop(shop_id: uuid.UUID) -> Shop:
    shop = await Shop.find_one(Shop.id == shop_id)
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found")
    return shop


async def _order_detail(order: Order) -> AdminOrderDetail:
    row = (await _order_rows([order]))[0]
    shop = await Shop.find_one(Shop.id == order.shop_id)
    owner = await User.find_one(User.id == shop.owner_id) if shop else None
    return AdminOrderDetail(**row.model_dump(), items=[OrderItemRead.model_validate(i) for i in order.items],
                            shop_owner_phone=owner.phone_number if owner else None, transcript=order.transcript)


# ---------- overview ----------

@router.get("/overview", response_model=AdminOverview)
async def overview():
    now = utcnow()
    # "Today" is the Indian calendar day, expressed in the UTC the database uses.
    today_start = datetime.combine((now + IST_OFFSET).date(), datetime.min.time()) - IST_OFFSET
    by_status = {
        # MongoDB returns the stored text ("paid"); some drivers/mocks give the enum.
        str(getattr(r["_id"], "value", r["_id"])): r["n"]
        for r in await _aggregate(Order, Order.find_all(), {"_id": "$status", "n": {"$sum": 1}})
    }
    recent = await Order.find_all().sort("-created_at").limit(8).to_list()
    return AdminOverview(
        customers=await User.find(User.role == UserRole.BUYER).count(),
        shop_owners=await User.find(User.role == UserRole.SELLER).count(),
        blocked_users=await User.find(User.is_blocked == True).count(),  # noqa: E712
        new_users_7d=await User.find(User.created_at >= now - timedelta(days=7), User.role != UserRole.ADMIN).count(),
        shops=await Shop.find_all().count(),
        paused_shops=await Shop.find(Shop.is_active == False).count(),  # noqa: E712
        orders=sum(by_status.values()),
        orders_by_status={s.value: by_status.get(s.value, 0) for s in OrderStatus},
        sales_today=await _sales_since(today_start),
        sales_7d=await _sales_since(now - timedelta(days=7)),
        sales_30d=await _sales_since(now - timedelta(days=30)),
        sales_all_time=await _sales_since(None),
        recent_orders=await _order_rows(recent),
    )


# ---------- shops ----------

@router.get("/shops", response_model=AdminShopList)
async def list_shops(q: str | None = None, status: str | None = None, limit: int = 20, offset: int = 0):
    """status: "active" or "paused" (anything else = all)."""
    limit, offset = _page(limit, offset)
    conditions = []
    pattern = _pattern(q)
    if pattern:
        owners = await User.find(
            User.role == UserRole.SELLER,
            Or(RegEx(User.phone_number, pattern), RegEx(User.name, pattern, "i")),
        ).limit(500).to_list()
        matches = [RegEx(Shop.shop_name, pattern, "i"), RegEx(Shop.address, pattern, "i")]
        if owners:
            matches.append(In(Shop.owner_id, [u.id for u in owners]))
        conditions.append(Or(*matches))
    if status == "active":
        conditions.append(Shop.is_active != False)  # noqa: E712 (shops made before pausing existed have no field)
    elif status == "paused":
        conditions.append(Shop.is_active == False)  # noqa: E712
    total = await Shop.find(*conditions).count()
    shops = await Shop.find(*conditions).sort("-created_at").skip(offset).limit(limit).to_list()
    return AdminShopList(items=await _shop_rows(shops), total=total, has_more=offset + len(shops) < total)


@router.get("/shops/{shop_id}", response_model=AdminShopDetail)
async def get_shop(shop_id: uuid.UUID):
    return await _shop_detail(await _get_shop(shop_id))


@router.patch("/shops/{shop_id}", response_model=AdminShopDetail)
async def set_shop_status(shop_id: uuid.UUID, payload: ShopStatusUpdate):
    """Pause (is_active=false) or resume a shop. A paused shop can't take
    new orders; orders already placed can still be completed."""
    await _get_shop(shop_id)
    await Shop.find_one(Shop.id == shop_id).update({"$set": {"is_active": payload.is_active}})
    return await _shop_detail(await _get_shop(shop_id))


# ---------- users ----------

@router.get("/users", response_model=AdminUserList)
async def list_users(q: str | None = None, role: UserRole | None = None, blocked: bool | None = None,
                     limit: int = 20, offset: int = 0):
    limit, offset = _page(limit, offset)
    conditions = []
    if role is not None:
        conditions.append(User.role == role)
    if blocked is True:
        conditions.append(User.is_blocked == True)  # noqa: E712
    elif blocked is False:
        conditions.append(User.is_blocked != True)  # noqa: E712
    pattern = _pattern(q)
    if pattern:
        conditions.append(Or(RegEx(User.phone_number, pattern), RegEx(User.name, pattern, "i"),
                             RegEx(User.email, pattern, "i")))
    total = await User.find(*conditions).count()
    users = await User.find(*conditions).sort("-created_at").skip(offset).limit(limit).to_list()
    return AdminUserList(items=await _user_rows(users), total=total, has_more=offset + len(users) < total)


@router.patch("/users/{user_id}", response_model=AdminUserRow)
async def set_user_blocked(user_id: uuid.UUID, payload: UserBlockUpdate):
    """Block (log out everywhere, can't log back in) or unblock an account.
    Admin accounts can't be blocked here: remove them from ADMIN_PHONES."""
    user = await User.find_one(User.id == user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == UserRole.ADMIN:
        raise HTTPException(status_code=400, detail="Admin accounts can't be blocked here.")
    await User.find_one(User.id == user_id).update({"$set": {"is_blocked": payload.is_blocked}})
    return (await _user_rows([await User.find_one(User.id == user_id)]))[0]


# ---------- orders ----------

@router.get("/orders", response_model=AdminOrderList)
async def list_orders(status: OrderStatus | None = None, shop_id: uuid.UUID | None = None,
                      buyer_id: uuid.UUID | None = None, q: str | None = None,
                      limit: int = 20, offset: int = 0):
    """q searches the customer's phone number or name."""
    limit, offset = _page(limit, offset)
    conditions = []
    if status is not None:
        conditions.append(Order.status == status)
    if shop_id is not None:
        conditions.append(Order.shop_id == shop_id)
    if buyer_id is not None:
        conditions.append(Order.buyer_id == buyer_id)
    pattern = _pattern(q)
    if pattern:
        conditions.append(Or(RegEx(Order.buyer_phone, pattern), RegEx(Order.buyer_name, pattern, "i")))
    total = await Order.find(*conditions).count()
    orders = await Order.find(*conditions).sort("-created_at").skip(offset).limit(limit).to_list()
    return AdminOrderList(items=await _order_rows(orders), total=total, has_more=offset + len(orders) < total)


@router.get("/orders/{order_id}", response_model=AdminOrderDetail)
async def get_order(order_id: uuid.UUID):
    order = await Order.find_one(Order.id == order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return await _order_detail(order)


@router.post("/orders/{order_id}/cancel", response_model=AdminOrderDetail)
async def admin_cancel_order(order_id: uuid.UUID):
    """Cancels a stuck order. Same rule as for shops: only while it's
    pending or being packed (a billed order has already taken stock)."""
    order = await Order.find_one(Order.id == order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    cancelled = await cancel_order(order)
    await manager.push_new_order(order.shop_id, {"event": "order_cancelled", "order_id": str(order_id)})
    return await _order_detail(cancelled)
