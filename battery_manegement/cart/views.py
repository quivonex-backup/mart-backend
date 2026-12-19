from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import CartItem
from .serializers import CartItemSerializer
from product.models import Product, ProductVariant


class AddToCartView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user
        product_id = request.data.get("product_id")
        variant_id = request.data.get("variant_id")
        quantity = request.data.get("quantity", 1)

        # Validate product ID
        if not product_id:
            return Response({
                "status": "error",
                "msg": "Product ID required."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Validate quantity
        try:
            if isinstance(quantity, bool):
                raise ValueError

            quantity = int(quantity)

            if quantity <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return Response({
                "status": "error",
                "msg": "Quantity must be a positive integer."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Get product
        try:
            product = Product.objects.get(id=product_id)

        except (Product.DoesNotExist, ValueError, TypeError):
            return Response({
                "status": "error",
                "msg": "Product not found."
            }, status=status.HTTP_404_NOT_FOUND)

        # Get selected variant
        variant = None

        if variant_id not in [None, ""]:

            try:
                variant = ProductVariant.objects.get(
                    id=variant_id,
                    product=product
                )

            except (
                ProductVariant.DoesNotExist,
                ValueError,
                TypeError
            ):
                return Response({
                    "status": "error",
                    "msg": "Selected variant not found for this product."
                }, status=status.HTTP_404_NOT_FOUND)

        # Calculate selected item's price
        if variant:
            unit_price = variant.get_final_price_with_offer()
            available_stock = variant.stock_quantity
        else:
            unit_price = product.get_final_price_with_offer()
            available_stock = None

        if available_stock is not None and available_stock < quantity:
            return Response({
                "status": "error",
                "msg": "Insufficient stock for selected variant.",
                "available_stock": available_stock
            }, status=status.HTTP_400_BAD_REQUEST)

        # Create or update cart item
        try:
            with transaction.atomic():

                cart_item, created = CartItem.objects.get_or_create(
                    user=user,
                    product=product,
                    variant=variant,
                    defaults={
                        "quantity": quantity
                    }
                )

                if not created:

                    new_quantity = cart_item.quantity + quantity

                    if (
                        variant
                        and new_quantity > variant.stock_quantity
                    ):
                        return Response({
                            "status": "error",
                            "msg": "Requested quantity exceeds available stock.",
                            "available_stock": variant.stock_quantity,
                            "cart_quantity": cart_item.quantity
                        }, status=status.HTTP_400_BAD_REQUEST)

                    cart_item.quantity = new_quantity
                    cart_item.save(update_fields=["quantity"])

                cart_item.refresh_from_db()

                # Recalculate price for the selected variant
                if cart_item.variant:
                    unit_price = (
                        cart_item.variant.get_final_price_with_offer()
                    )
                else:
                    unit_price = (
                        cart_item.product.get_final_price_with_offer()
                    )

                serializer = CartItemSerializer(
                    cart_item,
                    context={"request": request}
                )

                return Response({
                    "status": "success",
                    "msg": (
                        "Added to cart successfully."
                        if created
                        else "Cart quantity updated successfully."
                    ),
                    "cart_item": serializer.data,
                    "pricing": {
                        "unit_price": str(unit_price),
                        "quantity": cart_item.quantity,
                        "total_price": str(
                            unit_price * cart_item.quantity
                        )
                    }
                }, status=(
                    status.HTTP_201_CREATED
                    if created
                    else status.HTTP_200_OK
                ))

        except Exception as e:
            # Development मध्ये actual error console मध्ये तपासा.
            print("AddToCartView Error:", str(e))

            return Response({
                "status": "error",
                "msg": "Unable to add item to cart."
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class CartListView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        cart_items = (
            CartItem.objects
            .filter(user=request.user)
            .select_related(
                "product",
                "variant"
            )
            .prefetch_related(
                "product__images"
            )
        )

        serializer = CartItemSerializer(
            cart_items,
            many=True,
            context={"request": request}
        )

        cart_data = []

        for item in cart_items:

            # Variant निवडला असल्यास त्याची price घ्या
            if item.variant_id:
                unit_price = item.variant.get_final_price_with_offer()
            else:
                unit_price = item.product.get_final_price_with_offer()

            item_data = CartItemSerializer(
                item,
                context={"request": request}
            ).data

            item_data["unit_price"] = str(unit_price)
            item_data["total_price"] = str(
                unit_price * item.quantity
            )

            cart_data.append(item_data)

        return Response({
            "status": "success",
            "cart_count": len(cart_data),
            "cart_items": cart_data
        }, status=status.HTTP_200_OK)


class CartListView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user

        cart_items = CartItem.objects.filter(user=user)\
            .select_related('product')\
            .prefetch_related('product__images')

        serializer = CartItemSerializer(cart_items, many=True)

        return Response({
            "status": "success",
            "cart_items": serializer.data
        })
        
        
        
class UpdateCartItemView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user

        cart_item_id = request.data.get("cart_item_id")
        quantity = request.data.get("quantity")

        # Validate cart item ID
        if not cart_item_id:
            return Response({
                "status": "error",
                "msg": "Cart item ID required."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Validate quantity
        try:
            if isinstance(quantity, bool):
                raise ValueError

            quantity = int(quantity)

            if quantity <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return Response({
                "status": "error",
                "msg": "Quantity must be a positive integer."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():

                # Get user's cart item
                try:
                    cart_item = CartItem.objects.select_for_update().get(
                        id=cart_item_id,
                        user=user
                    )

                except CartItem.DoesNotExist:
                    return Response({
                        "status": "error",
                        "msg": "Cart item not found."
                    }, status=status.HTTP_404_NOT_FOUND)

                product = cart_item.product
                variant = cart_item.variant

                # Check variant stock
                if variant:

                    variant.refresh_from_db()

                    available_stock = variant.stock_quantity

                    if quantity > available_stock:
                        return Response({
                            "status": "error",
                            "msg": "Requested quantity exceeds available stock.",
                            "available_stock": available_stock,
                            "requested_quantity": quantity
                        }, status=status.HTTP_400_BAD_REQUEST)

                    unit_price = variant.get_final_price_with_offer()

                else:

                    unit_price = product.get_final_price_with_offer()

                    # Product stock check if stock field exists
                    available_stock = getattr(
                        product,
                        "stock_quantity",
                        None
                    )

                    if available_stock is not None and quantity > available_stock:
                        return Response({
                            "status": "error",
                            "msg": "Insufficient stock.",
                            "available_stock": available_stock
                        }, status=status.HTTP_400_BAD_REQUEST)

                # Update quantity
                cart_item.quantity = quantity
                cart_item.save(update_fields=["quantity"])

                cart_item.refresh_from_db()

                # Serialize
                serializer = CartItemSerializer(
                    cart_item,
                    context={"request": request}
                )

                return Response({
                    "status": "success",
                    "msg": "Cart quantity updated successfully.",
                    "cart_item": serializer.data,
                    "pricing": {
                        "unit_price": str(unit_price),
                        "quantity": cart_item.quantity,
                        "total_price": str(
                            unit_price * cart_item.quantity
                        )
                    }
                }, status=status.HTTP_200_OK)

        except Exception as e:

            print("UpdateCartItemView Error:", str(e))

            return Response({
                "status": "error",
                "msg": "Unable to update cart item."
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        

class DeleteCartItemView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        cart_item_id = request.data.get("cart_item_id")

        if not cart_item_id:
            return Response(
                {"status": False, "message": "cart_item_id is required"},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            cart_item = CartItem.objects.get(id=cart_item_id, user=user)
        except CartItem.DoesNotExist:
            return Response(
                {"status": False, "message": "Cart item not found"},
                status=status.HTTP_404_NOT_FOUND
            )

        cart_item.delete()

        return Response(
            {"status": True, "message": "Item removed from cart"},
            status=status.HTTP_200_OK
        )           