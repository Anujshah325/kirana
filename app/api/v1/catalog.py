import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_seller
from app.models.user import User
from app.models.catalog import Product, ProductStatus
from app.models.order import OrderItem, OrderItemStatus
from app.schemas.catalog import (
    ExtractedLabel, ProductCreate, ProductRead, ProductUpdate,
    OnTheFlyProductCreate, ProductListResponse,
)
from app.services.vision_ai_service import extract_product_label
from app.services.storage_service import upload_product_image
from app.services.authorization import get_owned_shop

router = APIRouter()


@router.post("/extract", response_model=ExtractedLabel)
async def extract_label(image: UploadFile = File(...)):
    """Proactive Cataloging, step 1: photo in, structured label out.
    Works for both logged-in sellers and draft preview users."""
    image_bytes = await image.read()
    content_type = image.content_type or "image/jpeg"
    extracted = await extract_product_label(image_bytes, content_type)
    image_url = await upload_product_image(image_bytes, content_type)
    return ExtractedLabel(**extracted, image_url=image_url)


@router.post("/prospects/{prospect_id}", response_model=ProductRead)
async def create_prospect_product(prospect_id: uuid.UUID, payload: ProductCreate, db: AsyncSession = Depends(get_db)):
    """Allows unverified users in draft preview mode to add inventory items to their prospect storefront."""
    from app.models.prospect import ShopProspect
    prospect = await db.get(ShopProspect, prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    product = Product(shop_id=None, prospect_id=prospect_id, **payload.model_dump())
    db.add(product)
    await db.commit()
    await db.refresh(product)
    return product


@router.get("/prospects/{prospect_id}", response_model=ProductListResponse)
async def list_prospect_catalog(prospect_id: uuid.UUID, q: str | None = None, limit: int = 20, offset: int = 0, db: AsyncSession = Depends(get_db)):
    limit = min(max(limit, 1), 100)
    query = select(Product).where(Product.prospect_id == prospect_id)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Product.product_name.ilike(like), Product.brand_name.ilike(like)))
    query = query.order_by(Product.product_name).offset(offset).limit(limit + 1)
    result = await db.execute(query)
    rows = result.scalars().all()
    return ProductListResponse(items=rows[:limit], has_more=len(rows) > limit)



@router.post("/shops/{shop_id}", response_model=ProductRead)
async def create_product(shop_id: uuid.UUID, payload: ProductCreate,
                          seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Proactive Cataloging, step 2: seller adds price/stock and publishes."""
    await get_owned_shop(db, shop_id, seller.id)
    product = Product(shop_id=shop_id, **payload.model_dump())
    db.add(product)
    await db.commit()
    await db.refresh(product)
    return product


@router.post("/shops/{shop_id}/on-the-fly", response_model=ProductRead)
async def create_product_on_the_fly(shop_id: uuid.UUID, payload: OnTheFlyProductCreate,
                                     seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Just-in-Time Cataloging: adds the item to the permanent catalog
    AND resolves the buyer's unlisted order item, in one call — this is
    what lets a shopkeeper start on Day 1 with an empty catalog."""
    await get_owned_shop(db, shop_id, seller.id)

    product_data = payload.model_dump(exclude={"order_item_id"})
    product = Product(shop_id=shop_id, **product_data)
    db.add(product)
    await db.flush()

    order_item = await db.get(OrderItem, payload.order_item_id)
    if not order_item:
        raise HTTPException(status_code=404, detail="Order item not found")
    order_item.product_id = product.id
    order_item.unit_price = payload.price
    order_item.status = OrderItemStatus.AVAILABLE

    await db.commit()
    await db.refresh(product)
    return product


@router.get("/shops/{shop_id}", response_model=ProductListResponse)
async def list_shop_catalog(shop_id: uuid.UUID, q: str | None = None, limit: int = 20, offset: int = 0,
                             db: AsyncSession = Depends(get_db)):
    """Loaded the instant a buyer scans the shop QR. Intentionally has
    no auth check — this is the public storefront view, meant to be
    readable by anyone who scans the shop's printed QR code. Out-of-
    stock items stay visible with a status flag rather than
    disappearing.

    `q` searches brand and product name. `limit`/`offset` paginate;
    fetching one extra row lets us report `has_more` without a
    separate COUNT query."""
    limit = min(max(limit, 1), 100)
    query = select(Product).where(Product.shop_id == shop_id)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Product.product_name.ilike(like), Product.brand_name.ilike(like)))
    query = query.order_by(Product.product_name).offset(offset).limit(limit + 1)

    result = await db.execute(query)
    rows = result.scalars().all()
    return ProductListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.patch("/{product_id}", response_model=ProductRead)
async def update_product(product_id: uuid.UUID, payload: ProductUpdate,
                          seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    product = await db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    await get_owned_shop(db, product.shop_id, seller.id)  # 404s if this isn't the seller's own product

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, field, value)
    product.status = ProductStatus.OUT_OF_STOCK if product.stock_quantity == 0 else ProductStatus.ACTIVE
    await db.commit()
    await db.refresh(product)
    return product
