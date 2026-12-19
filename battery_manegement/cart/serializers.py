# from rest_framework import serializers

# from django.conf import settings


# class CartItemSerializer(serializers.ModelSerializer):

#     user_name = serializers.CharField(source="user.username", read_only=True)
#     product_name = serializers.CharField(source="product.name", read_only=True)
#     product_image = serializers.SerializerMethodField()

#     class Meta:
#         model = CartItem
#         fields = [
#             'id',
#             'user',
#             'user_name',
#             'product',
#             'product_name',
#             'product_image',
#             'quantity',
#             'added_at'
#         ]
#         read_only_fields = ['id', 'user', 'added_at']

#     def get_product_image(self, obj):
#         image = obj.product.images.first()   # first product image
#         if image:
#             return f"https://{settings.AWS_S3_CUSTOM_DOMAIN}/{image.image_s3_key}"
#         return None



from decimal import Decimal, ROUND_HALF_UP
from rest_framework import serializers
from .models import CartItem

class CartItemSerializer(serializers.ModelSerializer):

    product_name = serializers.CharField(
        source="product.name",
        read_only=True
    )

    variant_id = serializers.IntegerField(
        source="variant.id",
        read_only=True,
        allow_null=True
    )

    variant_attributes = serializers.SerializerMethodField()
    unit_price = serializers.SerializerMethodField()
    total_price = serializers.SerializerMethodField()
    variant_image = serializers.SerializerMethodField()

    base_price = serializers.SerializerMethodField()
    discount_amount = serializers.SerializerMethodField()
    gst_amount = serializers.SerializerMethodField()

    class Meta:
        model = CartItem
        fields = [
            "id",
            "product",
            "product_name",
            "variant_id",
            "variant_attributes",
            "variant_image",
            "quantity",
            "base_price",
            "discount_amount",
            "gst_amount",
            "unit_price",
            "total_price",
            "added_at",
        ]

    def get_variant_attributes(self, obj):
        if obj.variant_id:
            return obj.variant.attributes
        return None

    def get_variant_image(self, obj):
        if obj.variant_id:
            return obj.variant.image_s3_key
        return obj.product.thumbnail_s3_key

    def get_base_price(self, obj):
        if obj.variant_id:
            price = obj.variant.price
        else:
            price = obj.product.price

        return str(Decimal(str(price or 0)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        ))

    def get_discount_amount(self, obj):
        base_price = Decimal(self.get_base_price(obj))

        if obj.variant_id:
            final_price = Decimal(str(
                obj.variant.get_final_price_with_offer()
            ))
        else:
            final_price = Decimal(str(
                obj.product.get_final_price_with_offer()
            ))

        discount = max(base_price - final_price, Decimal("0.00"))

        return str(discount.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        ))

    def get_gst_amount(self, obj):
        if obj.variant_id:
            product = obj.product
            final_price = Decimal(str(
                obj.variant.get_final_price_with_offer()
            ))
        else:
            product = obj.product
            final_price = Decimal(str(
                product.get_final_price_with_offer()
            ))

        gst_percent = Decimal(str(product.GST_percent or 0))

        gst = final_price * gst_percent / Decimal("100")

        return str(gst.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        ))

    def get_unit_price(self, obj):
        if obj.variant_id:
            price = obj.variant.get_final_price_with_offer()
        else:
            price = obj.product.get_final_price_with_offer()

        return str(Decimal(str(price or 0)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        ))

    def get_total_price(self, obj):
        if obj.variant_id:
            price = Decimal(str(
                obj.variant.get_final_price_with_offer()
            ))
        else:
            price = Decimal(str(
                obj.product.get_final_price_with_offer()
            ))

        total = price * obj.quantity

        return str(total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        ))
