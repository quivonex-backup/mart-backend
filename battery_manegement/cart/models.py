from django.db import models # type: ignore
from accounts.models import User  # तुझा custom User model
from product.models import Product,ProductVariant
# तुझा Product model

class CartItem(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="cart_items"
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE
    )

    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="cart_items"
    )

    quantity = models.PositiveIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "product", "variant"],
                name="unique_user_product_variant_cart"
            )
        ]

    def __str__(self):
        return (
            f"{self.user.username} - {self.product.name} "
            f"({self.quantity})"
        )