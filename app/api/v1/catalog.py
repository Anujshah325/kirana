import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from app.api.deps import get_current_seller
from app.models.user import User
from app.models.catalog import Product, ProductStatus
from app.models.order import Order, OrderItemStatus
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
async def create_prospect_product(prospect_id: uuid.UUID, payload: ProductCreate):
    """Allows unverified users in draft preview mode to add inventory items to their prospect storefront."""
    from app.models.prospect import ShopProspect
    prospect = await ShopProspect.find_one(ShopProspect.id == prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    product = Product(shop_id=None, prospect_id=prospect_id, **payload.model_dump())
    await product.insert()
    return product


@router.get("/prospects/{prospect_id}", response_model=ProductListResponse)
async def list_prospect_catalog(prospect_id: uuid.UUID, q: str | None = None, limit: int = 20, offset: int = 0):
    limit = min(max(limit, 1), 100)
    criteria = {"prospect_id": prospect_id}
    if q:
        criteria["$or"] = [
            {"product_name": {"$regex": q, "$options": "i"}},
            {"brand_name": {"$regex": q, "$options": "i"}},
        ]
    rows = await Product.find(criteria).sort("product_name").skip(offset).limit(limit + 1).to_list()
    return ProductListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.post("/shops/{shop_id}", response_model=ProductRead)
async def create_product(shop_id: uuid.UUID, payload: ProductCreate,
                          seller: User = Depends(get_current_seller)):
    """Proactive Cataloging, step 2: seller adds price/stock and publishes."""
    await get_owned_shop(None, shop_id, seller.id)
    product = Product(shop_id=shop_id, **payload.model_dump())
    await product.insert()
    return product


@router.post("/shops/{shop_id}/on-the-fly", response_model=ProductRead)
async def create_product_on_the_fly(shop_id: uuid.UUID, payload: OnTheFlyProductCreate,
                                     seller: User = Depends(get_current_seller)):
    """Just-in-Time Cataloging: adds the item to the permanent catalog
    AND resolves the buyer's unlisted order item, in one call."""
    await get_owned_shop(None, shop_id, seller.id)

    product_data = payload.model_dump(exclude={"order_item_id"})
    product = Product(shop_id=shop_id, **product_data)
    await product.insert()

    order = await Order.find_one({"items.id": payload.order_item_id})
    if not order:
        raise HTTPException(status_code=404, detail="Order item not found")
    
    found = False
    for item in order.items:
        if item.id == payload.order_item_id:
            item.product_id = product.id
            item.unit_price = payload.price
            item.status = OrderItemStatus.AVAILABLE
            found = True
            break
            
    if not found:
        raise HTTPException(status_code=404, detail="Order item not found")
        
    await order.save()
    return product


@router.get("/shops/{shop_id}", response_model=ProductListResponse)
async def list_shop_catalog(shop_id: uuid.UUID, q: str | None = None, limit: int = 20, offset: int = 0):
    """Loaded the instant a buyer scans the shop QR."""
    limit = min(max(limit, 1), 100)
    criteria = {"shop_id": shop_id}
    if q:
        criteria["$or"] = [
            {"product_name": {"$regex": q, "$options": "i"}},
            {"brand_name": {"$regex": q, "$options": "i"}},
        ]
    rows = await Product.find(criteria).sort("product_name").skip(offset).limit(limit + 1).to_list()
    return ProductListResponse(items=rows[:limit], has_more=len(rows) > limit)


@router.patch("/{product_id}", response_model=ProductRead)
async def update_product(product_id: uuid.UUID, payload: ProductUpdate,
                          seller: User = Depends(get_current_seller)):
    product = await Product.find_one(Product.id == product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    await get_owned_shop(None, product.shop_id, seller.id)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, field, value)
    product.status = ProductStatus.OUT_OF_STOCK if product.stock_quantity == 0 else ProductStatus.ACTIVE
    await product.save()
    return product
