"""Stock reservation for the Shiprocket checkout flow.

Stock is taken from ``Product.stock_quantity`` when a checkout is created and
given back once if the child order is cancelled. ``ShipOrder.stock_reserved``
marks orders that currently hold stock, so releases are idempotent and orders
created before this feature are never credited back.
"""

from django.db import transaction
from django.db.models import F

from product.models import Product


class InsufficientStock(Exception):
    """Raised when a product does not have enough stock for the order."""

    def __init__(self, product, available):
        self.product = product
        self.available = available
        super().__init__(
            f"Insufficient stock for {product.name}. Available: {available}."
        )


def reserve_stock(quantities, products):
    """Atomically subtract stock for ``{product_id: quantity}``.

    Must run inside ``transaction.atomic`` so a failure rolls back every
    earlier subtraction. Rows are locked in id order to avoid deadlocks.
    """
    by_id = {product.id: product for product in products}
    for product_id in sorted(quantities):
        quantity = quantities[product_id]
        updated = Product.objects.filter(
            id=product_id, stock_quantity__gte=quantity
        ).update(stock_quantity=F("stock_quantity") - quantity)
        if not updated:
            current = (
                Product.objects.filter(id=product_id)
                .values_list("stock_quantity", flat=True)
                .first()
            )
            raise InsufficientStock(by_id[product_id], current or 0)


def release_reserved_stock(order):
    """Give back stock held by ``order`` once. Returns True if released."""
    with transaction.atomic():
        locked = type(order).objects.select_for_update().get(pk=order.pk)
        if not locked.stock_reserved:
            return False
        for item in locked.itemss.all():
            Product.objects.filter(id=item.product_id).update(
                stock_quantity=F("stock_quantity") + item.quantity
            )
        locked.stock_reserved = False
        locked.save(update_fields=["stock_reserved", "updated_at"])
    order.stock_reserved = False
    return True
