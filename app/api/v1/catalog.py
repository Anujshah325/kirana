import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from app.ai import context as ai_context
from app.core.rate_limit import ai_limit_per_ip
from app.api.deps import get_current_seller
from app.models.user import User
from app.models.catalog import Product, ProductStatus
from app.models.order import Order, OrderItemStatus, OrderStatus
from app.models.prospect import ShopProspect
from app.schemas.catalog import (
    ExtractedLabel, ProductCreate, ProductRead, ProductUpdate,
    OnTheFlyProductCreate, ProductListResponse,
)
from app.services.vision_ai_service import extract_product_label
from app.services.storage_service import read_image_upload, upload_product_image
from app.services.authorization import get_owned_shop
from app.services.order_service import update_order_item_atomic
from app.utils.time import utcnow

router = APIRouter()


def _status_for(stock: int) -> ProductStatus:
    return ProductStatus.OUT_OF_STOCK if stock <= 0 else ProductStatus.ACTIVE


async def _search(criteria: dict, q: str | None, limit: int, offset: int) -> ProductListResponse:
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    if q:
        pattern = re.escape(q[:100])  # user text is a literal search, not a regex
        criteria["$or"] = [
            {"product_name": {"$regex": pattern, "$options": "i"}},
            {"brand_name": {"$regex": pattern, "$options": "i"}},
        ]
    rows = await Product.find(criteria).sort("product_name").skip(offset).limit(limit + 1).to_list()
    return ProductListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.post("/extract", response_model=ExtractedLabel, dependencies=[Depends(ai_limit_per_ip)])
async def extract_label(image: UploadFile = File(...)):
    """Proactive Cataloging, step 1: photo in, structured label out.
    Works for both logged-in sellers and draft preview users."""
    image_bytes, content_type = await read_image_upload(image)
    extracted = await extract_product_label(image_bytes, content_type)
    image_url = await upload_product_image(image_bytes, content_type)
    return ExtractedLabel(**extracted, image_url=image_url, ai_call_id=ai_context.last_call_id())


@router.post("/prospects/{prospect_id}", response_model=ProductRead)
async def create_prospect_product(prospect_id: uuid.UUID, payload: ProductCreate):
    """Allows unverified users in draft preview mode to add inventory items to their prospect storefront."""
    prospect = await ShopProspect.find_one(ShopProspect.id == prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    if prospect.status == "CONVERTED":
        # Its products already moved to the real shop; anything added
        # now would be orphaned (and this endpoint is unauthenticated).
        raise HTTPException(status_code=400, detail="This store is already set up; add products from your shop instead")
    product = Product(shop_id=None, prospect_id=prospect_id, status=_status_for(payload.stock_quantity),
                      **payload.model_dump())
    await product.insert()
    return product


@router.get("/prospects/{prospect_id}", response_model=ProductListResponse)
async def list_prospect_catalog(prospect_id: uuid.UUID, q: str | None = None, limit: int = 20, offset: int = 0):
    return await _search({"prospect_id": prospect_id}, q, limit, offset)


@router.post("/shops/{shop_id}", response_model=ProductRead)
async def create_product(shop_id: uuid.UUID, payload: ProductCreate,
                          seller: User = Depends(get_current_seller)):
    """Proactive Cataloging, step 2: seller adds price/stock and publishes."""
    await get_owned_shop(None, shop_id, seller.id)
    product = Product(shop_id=shop_id, status=_status_for(payload.stock_quantity), **payload.model_dump())
    await product.insert()
    return product


@router.post("/shops/{shop_id}/on-the-fly", response_model=ProductRead)
async def create_product_on_the_fly(shop_id: uuid.UUID, payload: OnTheFlyProductCreate,
                                     seller: User = Depends(get_current_seller)):
    """Just-in-Time Cataloging: adds the item to the permanent catalog
    AND resolves the buyer's unlisted order item, in one call."""
    await get_owned_shop(None, shop_id, seller.id)

    # Find the item among THIS shop's orders, and validate it before
    # creating anything — otherwise a seller could attach products to
    # another shop's order, or leave an orphan product behind on a 404.
    order = await Order.find_one({"shop_id": shop_id, "items.id": payload.order_item_id})
    item = next((i for i in order.items if i.id == payload.order_item_id), None) if order else None
    if not order or not item:
        raise HTTPException(status_code=404, detail="Order item not found")
    if order.status not in (OrderStatus.PENDING, OrderStatus.FULFILLING):
        raise HTTPException(status_code=400, detail=f"Order is already {order.status.value}; items can't be changed")

    product_data = payload.model_dump(exclude={"order_item_id"})
    product = Product(shop_id=shop_id, status=_status_for(payload.stock_quantity), **product_data)
    await product.insert()

    resolved = await update_order_item_atomic(order.id, payload.order_item_id, {
        "product_id": product.id,
        "unit_price": float(payload.price),
        "status": OrderItemStatus.AVAILABLE,
    })
    if not resolved:
        # The order was billed/cancelled meanwhile: don't leave the item
        # half-resolved. The product itself is still a valid catalog item.
        raise HTTPException(
            status_code=409,
            detail="The product was added to your catalog, but this order was just billed or cancelled",
        )
    return product


@router.get("/shops/{shop_id}", response_model=ProductListResponse)
async def list_shop_catalog(shop_id: uuid.UUID, q: str | None = None, limit: int = 20, offset: int = 0):
    """Loaded the instant a buyer scans the shop QR."""
    return await _search({"shop_id": shop_id}, q, limit, offset)


@router.patch("/{product_id}", response_model=ProductRead)
async def update_product(product_id: uuid.UUID, payload: ProductUpdate,
                          seller: User = Depends(get_current_seller)):
    product = await Product.find_one(Product.id == product_id)
    if not product or product.shop_id is None:
        raise HTTPException(status_code=404, detail="Product not found")
    await get_owned_shop(None, product.shop_id, seller.id)

    # Only the fields being changed are written (no whole-document save),
    # so editing a price can't undo a stock deduction from a sale that
    # happened after this product was read.
    changes = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if "stock_quantity" in changes:
        changes["status"] = _status_for(changes["stock_quantity"])
    changes["updated_at"] = utcnow()
    await Product.find_one(Product.id == product_id).update({"$set": changes})
    return await Product.find_one(Product.id == product_id)
