import uuid
from beanie.odm.operators.update.general import Inc, Set
from app.models.catalog import Product, ProductStatus
from app.utils.time import utcnow


async def deduct_stock(product_id: uuid.UUID, quantity: int, shop_id: uuid.UUID | None = None) -> bool:
    """Atomically removes `quantity` units from a product, never going
    below zero, and flips it to OUT_OF_STOCK at zero. Uses conditional
    `$inc` updates instead of read-modify-save, so two sales at the same
    moment can't overwrite each other's deduction.

    If `shop_id` is given the product must belong to that shop.
    Returns False if the product wasn't found (or isn't the shop's)."""
    if quantity <= 0:
        return False
    filters = [Product.id == product_id]
    if shop_id is not None:
        filters.append(Product.shop_id == shop_id)

    if await Product.find_one(*filters).count() == 0:
        return False

    result = await Product.find_one(*filters, Product.stock_quantity >= quantity).update(
        Inc({Product.stock_quantity: -quantity}), Set({Product.updated_at: utcnow()})
    )
    if not getattr(result, "modified_count", 0):
        # Not enough stock to cover the sale: clamp to zero.
        await Product.find_one(*filters).update(Set({Product.stock_quantity: 0, Product.updated_at: utcnow()}))

    await Product.find_one(*filters, Product.stock_quantity <= 0).update(
        Set({Product.status: ProductStatus.OUT_OF_STOCK})
    )
    return True
