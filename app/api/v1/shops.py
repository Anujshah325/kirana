import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_seller
from app.models.user import User
from app.models.shop import Shop
from app.schemas.shop import ShopCreate, ShopUpdate, ShopRead, ShopQRResponse
from app.services.qr_service import generate_qr_token, generate_qr_image_base64, decode_qr_token
from app.services.authorization import get_owned_shop

router = APIRouter()


@router.get("/mine", response_model=ShopRead)
async def get_my_shop(seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    """Called right after login to decide whether to show shop-setup
    onboarding or go straight to the dashboard."""
    result = await db.execute(select(Shop).where(Shop.owner_id == seller.id))
    shop = result.scalar_one_or_none()
    if not shop:
        raise HTTPException(status_code=404, detail="No shop found for this seller")
    return shop


@router.post("", response_model=ShopRead)
async def create_shop(payload: ShopCreate, seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(Shop).where(Shop.owner_id == seller.id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="You already have a shop")
    
    shop_data = payload.model_dump(exclude_unset=True)
    prospect_id = shop_data.pop("prospect_id", None)
    
    if prospect_id:
        from app.models.prospect import ShopProspect
        prospect = await db.get(ShopProspect, prospect_id)
        if prospect:
            prospect.status = "CONVERTED"
            if not shop_data.get("banner_image_url") and prospect.banner_image_url:
                shop_data["banner_image_url"] = prospect.banner_image_url
            if not shop_data.get("gst_number") and prospect.gst_number:
                shop_data["gst_number"] = prospect.gst_number
            if not shop_data.get("payment_qr_url") and prospect.payment_qr_url:
                shop_data["payment_qr_url"] = prospect.payment_qr_url

    shop = Shop(owner_id=seller.id, qr_token="", **shop_data)
    db.add(shop)
    await db.flush()
    shop.qr_token = generate_qr_token(shop.id, "shop")

    # Migrate draft preview products created under this prospect to the newly active shop
    if prospect_id:
        from app.models.catalog import Product
        from sqlalchemy import update
        await db.execute(update(Product).where(Product.prospect_id == prospect_id).values(shop_id=shop.id, prospect_id=None))

    await db.commit()
    await db.refresh(shop)
    return shop


@router.patch("/{shop_id}", response_model=ShopRead)
async def update_shop(shop_id: uuid.UUID, payload: ShopUpdate,
                       seller: User = Depends(get_current_seller), db: AsyncSession = Depends(get_db)):
    shop = await get_owned_shop(db, shop_id, seller.id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(shop, field, value)
    await db.commit()
    await db.refresh(shop)
    return shop


@router.get("/{shop_id}/qr", response_model=ShopQRResponse)
async def get_shop_qr(shop_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Owners print this and paste it at the counter (Module 1)."""
    shop = await db.get(Shop, shop_id)
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found")
    return ShopQRResponse(qr_token=shop.qr_token, qr_image_base64=generate_qr_image_base64(shop.qr_token))


@router.get("/by-qr/{token}", response_model=ShopRead)
async def get_shop_by_qr(token: str, db: AsyncSession = Depends(get_db)):
    """Called the moment a buyer scans the physical shop QR code."""
    payload = decode_qr_token(token)
    if not payload or payload.get("type") != "shop":
        raise HTTPException(status_code=400, detail="Invalid QR code")
    shop = await db.get(Shop, uuid.UUID(payload["id"]))
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found")
    return shop
