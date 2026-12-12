import uuid
from fastapi import APIRouter, Depends, HTTPException
from app.api.deps import get_current_seller
from app.models.user import User
from app.models.shop import Shop
from app.models.prospect import ShopProspect
from app.models.catalog import Product
from beanie.operators import Set
from app.utils.time import utcnow
from app.schemas.shop import ShopCreate, ShopUpdate, ShopRead, ShopQRResponse
from app.services.qr_service import generate_qr_token, generate_qr_image_base64, decode_qr_token
from app.services.authorization import get_owned_shop

router = APIRouter()


@router.get("/mine", response_model=ShopRead)
async def get_my_shop(seller: User = Depends(get_current_seller)):
    """Called right after login to decide whether to show shop-setup
    onboarding or go straight to the dashboard."""
    shop = await Shop.find_one(Shop.owner_id == seller.id)
    if not shop:
        raise HTTPException(status_code=404, detail="No shop found for this seller")
    return shop


@router.post("", response_model=ShopRead)
async def create_shop(payload: ShopCreate, seller: User = Depends(get_current_seller)):
    existing = await Shop.find_one(Shop.owner_id == seller.id)
    if existing:
        raise HTTPException(status_code=400, detail="You already have a shop")
    
    shop_data = payload.model_dump(exclude_unset=True)
    prospect_id = shop_data.pop("prospect_id", None)
    
    prospect = None
    if prospect_id:
        prospect = await ShopProspect.find_one(ShopProspect.id == prospect_id)

    if prospect is None:
        prospect_id = None  # stale/unknown draft id: just create a plain shop
    else:
        # Claim it atomically: only a not-yet-converted prospect can become
        # a shop, so two sellers can't both take over the same draft
        # store (and its products).
        claimed = await ShopProspect.find_one(
            ShopProspect.id == prospect_id, ShopProspect.status != "CONVERTED"
        ).update(Set({ShopProspect.status: "CONVERTED", ShopProspect.updated_at: utcnow()}))
        if not getattr(claimed, "modified_count", 0):
            raise HTTPException(status_code=400, detail="This store has already been claimed")
        if not shop_data.get("banner_image_url") and prospect.banner_image_url:
            shop_data["banner_image_url"] = prospect.banner_image_url
        if not shop_data.get("gst_number") and prospect.gst_number:
            shop_data["gst_number"] = prospect.gst_number
        if not shop_data.get("payment_qr_url") and prospect.payment_qr_url:
            shop_data["payment_qr_url"] = prospect.payment_qr_url

    shop_id = uuid.uuid4()
    shop = Shop(id=shop_id, owner_id=seller.id, qr_token=generate_qr_token(shop_id, "shop"), **shop_data)
    await shop.insert()

    # Two "create shop" taps at once both pass the check above. Keep only
    # the first-created shop; the loser undoes its insert (and its claim
    # on the draft store) so the seller ends up with exactly one shop.
    mine = await Shop.find(Shop.owner_id == seller.id).sort("+created_at", "+_id").to_list()
    if mine and mine[0].id != shop.id:
        await shop.delete()
        if prospect_id:
            await ShopProspect.find_one(ShopProspect.id == prospect_id).update(
                Set({ShopProspect.status: "DRAFT", ShopProspect.updated_at: utcnow()})
            )
        raise HTTPException(status_code=400, detail="You already have a shop")

    # Migrate draft preview products created under this prospect to the newly active shop
    if prospect_id:
        products = await Product.find(Product.prospect_id == prospect_id).to_list()
        for prod in products:
            prod.shop_id = shop.id
            prod.prospect_id = None
            prod.updated_at = utcnow()
            await prod.save()

    return shop


@router.patch("/{shop_id}", response_model=ShopRead)
async def update_shop(shop_id: uuid.UUID, payload: ShopUpdate,
                       seller: User = Depends(get_current_seller)):
    await get_owned_shop(None, shop_id, seller.id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("shop_name", "") is None:
        changes.pop("shop_name")  # "no change", never "no name"
    if changes:
        await Shop.find_one(Shop.id == shop_id).update({"$set": changes})
    return await Shop.find_one(Shop.id == shop_id)


@router.get("/{shop_id}/qr", response_model=ShopQRResponse)
async def get_shop_qr(shop_id: uuid.UUID):
    """Owners print this and paste it at the counter (Module 1)."""
    shop = await Shop.find_one(Shop.id == shop_id)
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found")
    return ShopQRResponse(qr_token=shop.qr_token, qr_image_base64=generate_qr_image_base64(shop.qr_token))


@router.get("/by-qr/{token}", response_model=ShopRead)
async def get_shop_by_qr(token: str):
    """Called the moment a buyer scans the physical shop QR code."""
    payload = decode_qr_token(token)
    if not payload or payload.get("type") != "shop":
        raise HTTPException(status_code=400, detail="Invalid QR code")
    shop = await Shop.find_one(Shop.id == uuid.UUID(payload["id"]))
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found")
    return shop
