import re
import requests
from rest_framework.views import APIView 
from rest_framework.response import Response
from shiprocket.serializers import ShipmentListSerializer
from company.models import Company
from product.models import Product
from order.models import Address
from state.services.shiprocket import ShiprocketService, get_shipping_rates
from state.services.shipping_package import calculate_package_dimensions
from battery_manegement.firebase import send_fcm_notification
from rest_framework_simplejwt.authentication import JWTAuthentication
from admin_profile.permissions import IsAdminOrSupport, IsPlatformAdmin
from rest_framework.permissions import IsAuthenticated
from decimal import Decimal, ROUND_HALF_UP
import random
from .models import ShipOrder, ShipOrderItem, ShipCheckout
from .stock import InsufficientStock, reserve_stock, release_reserved_stock
from .throttles import ShippingRateThrottle
from .models import ReturnOrder
from django.db.models import Q
import uuid
from django.db.models import Q, Prefetch   
from .serializers import ReplaceOrderListSerializer 

def select_surface_courier(shiprocket_response):
    """Choose Shiprocket's recommended surface courier, or the first surface option."""
    data = shiprocket_response.get("data") or {}
    surface_couriers = [
        courier for courier in (data.get("available_courier_companies") or [])
        if courier.get("is_surface") is True
    ]
    recommended_id = data.get("recommended_courier_company_id")
    recommended = next(
        (courier for courier in surface_couriers
         if courier.get("courier_company_id") == recommended_id),
        None,
    )
    return surface_couriers, recommended or (surface_couriers[0] if surface_couriers else None)


def calculate_courier_charge(courier, cod=False):
    """Calculate freight and the optional COD fee consistently for both quote endpoints."""
    freight = Decimal(str(courier.get("freight_charge") or 0))
    cod_fee = Decimal(str(courier.get("cod_charges") or 0)) if cod else Decimal("0.00")
    return (freight + cod_fee).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class ShippingRateAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    throttle_classes = [ShippingRateThrottle]

    def post(self, request):

        # =====================================================
        # GET REQUEST DATA
        # =====================================================

        items = request.data.get("items")
        product_ids = request.data.get("product_ids")
        address_id = request.data.get("address_id")

        payment_method = request.data.get(
            "payment_method",
            "Prepaid"
        )

        # =====================================================
        # VALIDATE PRODUCT IDS
        # =====================================================

        if items is None and not product_ids:
            return Response(
                {
                    "status": False,
                    "message": "items or product_ids is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        quantities = {}
        if items is not None:
            if not isinstance(items, list) or not items:
                return Response(
                    {"status": False, "message": "items must be a non-empty array."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                for row in items:
                    product_id = int(row["product_id"])
                    quantity = int(row["quantity"])
                    if product_id < 1 or quantity < 1:
                        raise ValueError
                    quantities[product_id] = quantities.get(product_id, 0) + quantity
            except (KeyError, TypeError, ValueError):
                return Response(
                    {"status": False, "message": "Each item needs a valid product_id and positive integer quantity."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif not isinstance(product_ids, list):
            return Response(
                {
                    "status": False,
                    "message": "product_ids must be an array."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        elif len(product_ids) == 0:
            return Response(
                {
                    "status": False,
                    "message": "At least one product_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )
        else:
            try:
                for raw_product_id in product_ids:
                    product_id = int(raw_product_id)
                    if product_id < 1:
                        raise ValueError
                    quantities[product_id] = quantities.get(product_id, 0) + 1
            except (TypeError, ValueError):
                return Response(
                    {"status": False, "message": "product_ids must contain valid positive integers."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # =====================================================
        # VALIDATE ADDRESS
        # =====================================================

        if not address_id:
            return Response(
                {
                    "status": False,
                    "message": "address_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # GET PRODUCTS + ADDRESS
        # =====================================================

        try:

            products = list(
                Product.objects
                .select_related("company")
                .filter(
                    id__in=quantities,
                    is_active=True
                )
            )

            # =================================================
            # NO PRODUCTS
            # =================================================

            if not products:
                return Response(
                    {
                        "status": False,
                        "message": "No products found."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # =================================================
            # CHECK MISSING PRODUCTS
            # =================================================

            found_ids = {
                product.id
                for product in products
            }

            missing_product_ids = [
                product_id
                for product_id in quantities
                if product_id not in found_ids
            ]

            if missing_product_ids:
                return Response(
                    {
                        "status": False,
                        "message": "Some products were not found.",
                        "missing_product_ids": missing_product_ids
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # =================================================
            # GET ADDRESS
            # =================================================

            address = Address.objects.get(
                id=address_id,
                user=request.user
            )

        except Address.DoesNotExist:

            return Response(
                {
                    "status": False,
                    "message": "Address not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        except Exception as e:

            return Response(
                {
                    "status": False,
                    "message": str(e)
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # SHIPPING CALCULATION
        # =====================================================

        try:

            # =================================================
            # COD
            # =================================================

            cod = (
                payment_method.lower()
                == "cod"
            )

            # =================================================
            # GROUP PRODUCTS BY COMPANY
            # =================================================

            company_products = {}

            for product in products:

                if not product.company:

                    return Response(
                        {
                            "status": False,
                            "message": (
                                f"Company not found for "
                                f"product {product.id}."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                company_id = product.company.id

                if company_id not in company_products:

                    company_products[company_id] = {
                        "company": product.company,
                        "products": []
                    }

                company_products[
                    company_id
                ]["products"].append(product)

            # =================================================
            # FINAL RESPONSE DATA
            # =================================================

            companies_data = []

            total_shipping_charge = 0.0

            # =================================================
            # PROCESS EACH COMPANY
            # =================================================

            for company_id, company_data in company_products.items():

                company = company_data["company"]
                company_product_list = company_data["products"]

                # =============================================
                # PICKUP PINCODE
                # =============================================

                if not company.pincode:

                    return Response(
                        {
                            "status": False,
                            "message": (
                                f"Pickup pincode missing "
                                f"for company {company.name}."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if not company.pickup_location:
                    return Response(
                        {
                            "status": False,
                            "message": f"Pickup location is missing for company {company.name}.",
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # =============================================
                # CALCULATE TOTAL WEIGHT & DIMENSIONS
                # =============================================

                company_products_data = []

                for product in company_product_list:
                    quantity = quantities[product.id]

                    weight = float(
                        product.weight or 0
                    )

                    length = float(
                        product.length or 0
                    )

                    breadth = float(
                        product.width or 0
                    )

                    height = float(
                        product.height or 0
                    )

                    company_products_data.append(
                        {
                            "product_id": product.id,

                            "product_name": product.name,

                            "weight": weight,

                            "length": length,

                            "breadth": breadth,

                            "height": height,
                            "quantity": quantity,
                        }
                    )

                package = calculate_package_dimensions(
                    (product, quantities[product.id])
                    for product in company_product_list
                )

                # =============================================
                # WEIGHT VALIDATION
                # =============================================

                if min(package.values()) <= 0:

                    return Response(
                        {
                            "status": False,
                            "message": (
                                f"Product dimensions and weight must be "
                                f"greater than 0 for company "
                                f"{company.name}."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # =============================================
                # SHIPROCKET API
                # =============================================

                shiprocket_response = (
                    ShiprocketService.check_serviceability(

                        pickup_pincode=company.pincode,

                        delivery_pincode=address.pincode,

                        weight=package["weight"],

                        length=package["length"],

                        breadth=package["breadth"],

                        height=package["height"],

                        cod=cod,
                    )
                )

                # =============================================
                # AVAILABLE COURIERS
                # =============================================

                surface_couriers, selected_surface_courier = select_surface_courier(
                    shiprocket_response
                )
                if not selected_surface_courier:
                    return Response(
                        {
                            "status": False,
                            "message": f"No surface courier is available for {company.name} pickup location.",
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                courier_list = []

                company_shipping_charge = 0.0

                # =============================================
                # RECOMMENDED COURIER ID
                # =============================================

                recommended_courier_company_id = (
                    selected_surface_courier.get("courier_company_id")
                    if selected_surface_courier else None
                )

                # =============================================
                # COURIER LIST
                # ONLY SURFACE
                # =============================================

                for courier in surface_couriers:

                    freight_charge = float(Decimal(str(courier.get("freight_charge") or 0)))
                    cod_charges = float(Decimal(str(courier.get("cod_charges") or 0)))

                    # =========================================
                    # TOTAL CHARGE
                    # =========================================

                    total_charge = float(calculate_courier_charge(courier, cod=cod))

                    courier_list.append(
                        {
                            "courier_company_id":
                                courier.get(
                                    "courier_company_id"
                                ),

                            "courier_name":
                                courier.get(
                                    "courier_name"
                                ),

                            "estimated_delivery_days":
                                courier.get(
                                    "estimated_delivery_days"
                                ),

                            "etd":
                                courier.get(
                                    "etd"
                                ),

                            "freight_charge":
                                freight_charge,

                            "cod_charges":
                                cod_charges,

                            "total_charge":
                                total_charge,

                            "rating":
                                courier.get(
                                    "rating"
                                ),

                            # Always TRUE because
                            # only surface courier
                            "is_surface": True,

                            "cod_available":
                                bool(
                                    courier.get(
                                        "cod"
                                    )
                                ),

                            "recommended":
                                bool(
                                    courier.get(
                                        "recommended_lt"
                                    )
                                ),

                            "pickup_available":
                                courier.get(
                                    "pickup_availability"
                                ),
                        }
                    )

                # =============================================
                # RECOMMENDED COURIER
                # =============================================

                recommended_courier = next(
                    (courier for courier in courier_list
                     if courier.get("courier_company_id") == recommended_courier_company_id),
                    None,
                )

                # =============================================
                # SHIPPING CHARGE
                # =============================================

                if recommended_courier:

                    company_shipping_charge = float(
                        recommended_courier.get(
                            "total_charge",
                            0
                        )
                    )

                total_shipping_charge += (
                    company_shipping_charge
                )

                # =============================================
                # COMPANY RESPONSE
                # =============================================

                companies_data.append(
                    {
                        "company_id":
                            company.id,

                        "company_name":
                            company.name,

                        "pickup_pincode":
                            company.pincode,

                        "delivery_pincode":
                            address.pincode,

                        "products":
                            company_products_data,

                        "shipment":
                            {
                                "total_weight":
                                    package["weight"],

                                "length":
                                    package["length"],

                                "breadth":
                                    package["breadth"],

                                "height":
                                    package["height"],
                            },

                        "recommended_courier_company_id":
                            (
                                recommended_courier[
                                    "courier_company_id"
                                ]
                                if recommended_courier
                                else None
                            ),

                        "recommended_courier":
                            recommended_courier,

                        "shipping_charge":
                            company_shipping_charge,

                        "total_couriers":
                            len(courier_list),

                        "couriers":
                            courier_list,
                    }
                )

            # =================================================
            # FINAL RESPONSE
            # =================================================

            return Response(
                {
                    "status": True,

                    "message":
                        "Surface shipping rates fetched successfully.",

                    "payment_method":
                        payment_method,

                    "cod":
                        cod,

                    "delivery_type":
                        "Surface",

                    "total_products":
                        len(products),

                    "total_companies":
                        len(companies_data),

                    "total_shipping_charge":
                        round(
                            total_shipping_charge,
                            2
                        ),

                    "companies":
                        companies_data,
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "status": False,
                    "message": str(e)
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            


class OrderCourierRatesAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        order_id = request.data.get("order_id")

        if not order_id:
            return Response(
                {
                    "success": False,
                    "message": "order_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            order = ShipOrder.objects.select_related(
                "product",
                "company",
                "address"
            ).get(id=order_id)

        except ShipOrder.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": "Order not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # Only the buyer, the seller company's owner, or an admin.
        role_name = getattr(getattr(request.user, "role", None), "role_name", "")
        if not (
            request.user.is_staff
            or request.user.is_superuser
            or str(role_name).lower() == "admin"
            or order.user_id == request.user.id
            or (
                order.company.user_id is not None
                and order.company.user_id == request.user.id
            )
        ):
            return Response(
                {
                    "success": False,
                    "message": "You are not allowed to view rates for this order."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        try:

            company = order.company
            address = order.address

            # ==========================================
            # 1. VALIDATE PINCODES
            # ==========================================

            if not company.pincode:
                return Response(
                    {
                        "success": False,
                        "message": "Company pickup pincode missing."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not address.pincode:
                return Response(
                    {
                        "success": False,
                        "message": "Customer delivery pincode missing."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==========================================
            # 2. GET ALL PRODUCTS IN SELLER ORDER
            # ==========================================

            order_items = list(
                order.itemss.select_related("product").all()
            )

            # Support older orders without ShipOrderItem records
            if order_items:

                package_items = [
                    (item.product, item.quantity)
                    for item in order_items
                ]

            else:

                package_items = [
                    (order.product, order.quantity)
                ]

            # ==========================================
            # 3. CALCULATE COMBINED PACKAGE
            # ==========================================

            package = calculate_package_dimensions(
                package_items
            )

            weight = package["weight"]
            length = package["length"]
            breadth = package["breadth"]
            height = package["height"]

            if min(weight, length, breadth, height) <= 0:
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Product dimensions and weight "
                            "must be greater than zero."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==========================================
            # 4. PAYMENT METHOD
            # ==========================================

            cod = (
                (order.payment_method or "").upper()
                == "COD"
            )

            # ==========================================
            # 5. SHIPROCKET COURIER RATES
            # ==========================================

            shiprocket_response = (
                ShiprocketService.check_serviceability(

                    pickup_pincode=company.pincode,

                    delivery_pincode=address.pincode,

                    weight=weight,

                    length=length,

                    breadth=breadth,

                    height=height,

                    cod=cod
                )
            )

            # ==========================================
            # 6. AVAILABLE COURIERS
            # ==========================================

            available_couriers = (
                shiprocket_response
                .get("data", {})
                .get(
                    "available_courier_companies",
                    []
                )
            )

            courier_list = []

            for courier in available_couriers:

                freight_charge = float(
                    courier.get(
                        "freight_charge",
                        0
                    ) or 0
                )

                cod_charges = float(
                    courier.get(
                        "cod_charges",
                        0
                    ) or 0
                )

                # Add COD fee only for COD orders
                rate = (
                    freight_charge + cod_charges
                    if cod else freight_charge
                )

                courier_list.append(
                    {
                        "courier_id": courier.get(
                            "courier_company_id"
                        ),

                        "rate": round(rate, 2)
                    }
                )

            # ==========================================
            # 7. NO COURIER AVAILABLE
            # ==========================================

            if not courier_list:
                return Response(
                    {
                        "success": False,
                        "message": "No courier available."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==========================================
            # 8. FINAL RESPONSE
            # ==========================================

            return Response(
                {
                    "success": True,
                    "data": courier_list
                },
                status=status.HTTP_200_OK
            )

        except (ValueError, TypeError) as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_400_BAD_REQUEST
            )



class MyOrdersAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user

        try:
            orders = (
                ShipOrder.objects
                .filter(user=user)
                .filter(
                    Q(payment_method="COD") |
                    Q(
                        payment_method="PREPAID",
                        payment_status=True
                    )
                )
                .select_related(
                    "company",
                    "product",
                    "address",
                    "shipment",
                    "replacement_request",
                    "replacement_of"
                )
                .prefetch_related(
                    Prefetch(
                        "return_orders",
                        queryset=ReturnOrder.objects.order_by(
                            "-created_at"
                        )
                    )
                )
                .order_by("-created_at")
            )

            data = []

            for order in orders:

                # =========================================
                # 1. SHIPMENT
                # =========================================

                shipment = getattr(
                    order,
                    "shipment",
                    None
                )

                shipment_data = None

                if shipment:
                    shipment_data = {
                        "shipment_id": shipment.shipment_id,
                        "shiprocket_order_id": shipment.shiprocket_order_id,
                        "awb_code": shipment.awb_code,
                        "courier_company": shipment.courier_company,
                        "tracking_url": shipment.tracking_url,
                        "shipping_charge": shipment.shipping_charge,
                        "pickup_status": shipment.pickup_status,
                        "status": shipment.status,
                        "label_url": shipment.label_url,
                        "manifest_url": shipment.manifest_url,
                    }

                # =========================================
                # 2. CANCELLATION
                # =========================================

                can_cancel = False

                if (
                    order.order_type != "REPLACEMENT"
                    and order.status not in [
                        "CANCELLED",
                        "DELIVERED",
                        "COMPLETED",
                        "RETURN_REQUESTED",
                        "RETURN_PICKUP",
                        "RETURN_IN_TRANSIT",
                        "RETURNED",
                        "REFUNDED"
                    ]
                ):
                    if shipment:
                        if shipment.status not in [
                            "ORDER_CANCELLED",
                            "CANCELLED",
                            "DELIVERED"
                        ]:
                            can_cancel = True
                    else:
                        can_cancel = True

                # =========================================
                # 3. RETURN DETAILS
                # =========================================

                return_orders = order.return_orders.all()

                return_order = (
                    return_orders[0]
                    if return_orders
                    else None
                )

                return_data = None

                if return_order:
                    return_data = {
                        "return_id": return_order.id,
                        "return_number": return_order.return_number,
                        "quantity": return_order.quantity,
                        "reason": return_order.reason,
                        "reason_note": return_order.reason_note,
                        "video_url": return_order.video_url,
                        "status": return_order.status,
                        "refund_amount": return_order.refund_amount,
                        "refund_status": return_order.refund_status,
                        "awb_code": return_order.awb_code,
                        "courier_company": return_order.courier_company,
                        "tracking_url": return_order.tracking_url,
                        "pickup_status": return_order.pickup_status,
                        "created_at": return_order.created_at
                    }

                # =========================================
                # 4. REPLACEMENT DETAILS
                # =========================================

                replacement_request = getattr(
                    order,
                    "replacement_request",
                    None
                )

                replacement_of = getattr(
                    order,
                    "replacement_of",
                    None
                )

                replacement_data = None

                if replacement_request:
                    replacement_data = {
                        "replace_id": replacement_request.id,
                        "replace_number": replacement_request.replace_number,
                        "quantity": replacement_request.quantity,
                        "reason": replacement_request.reason,
                        "reason_note": replacement_request.reason_note,
                        "video_url": replacement_request.video_url,
                        "status": replacement_request.status,
                        "replacement_order_id": (
                            replacement_request.replacement_order_id
                        ),
                        "created_at": replacement_request.created_at
                    }

                # =========================================
                # 5. ORDER DATA
                # =========================================

                data.append({

                    "order_id": order.id,
                    "order_number": order.order_number,

                    "order_type": order.order_type,

                    "original_order_id": (
                        replacement_of.original_order_id
                        if replacement_of else None
                    ),

                    "company": {
                        "id": order.company.id
                        if order.company else None,

                        "name": order.company.name
                        if order.company else None
                    },

                    "product": {
                        "id": order.product.id
                        if order.product else None,

                        "name": order.product.name
                        if order.product else None,

                        "thumbnail_s3_key": (
                            order.product.thumbnail_s3_key
                            if order.product
                            and order.product.thumbnail_s3_key
                            else None
                        ),

                        "quantity": order.quantity
                    },

                    "address": {
                        "id": order.address.id
                        if order.address else None,

                        "name": (
                            order.address.full_name
                            if order.address else None
                        ),

                        "address": (
                            order.address.address_line1
                            if order.address else None
                        ),

                        "address_line2": (
                            order.address.address_line2
                            if order.address else None
                        ),

                        "city": (
                            order.address.city
                            if order.address else None
                        ),

                        "state": (
                            order.address.state
                            if order.address else None
                        ),

                        "pincode": (
                            order.address.pincode
                            if order.address else None
                        ),

                        "mobile": (
                            order.address.mobile_no
                            if order.address else None
                        )
                    },

                    "price": order.subtotal,
                    "subtotal": order.subtotal,
                    "shipping_charge": order.shipping_charge,
                    "tax_amount": order.tax_amount,
                    "discount_amount": order.discount_amount,
                    "total_amount": order.total_amount,

                    "payment_method": order.payment_method,
                    "payment_status": order.payment_status,
                    "payment_required": order.payment_required,

                    "status": order.status,
                    "can_cancel": can_cancel,

                    "shipment": shipment_data,
                    "delivered_date": order.delivered_date,
                    "notes": order.notes,

                    # Return information
                    "return_number": (
                        return_order.return_number
                        if return_order else None
                    ),

                    "return_details": return_data,

                    # Replacement information
                    "replacement_details": replacement_data,

                    "created_at": order.created_at,
                    "updated_at": order.updated_at
                })

            return Response({
                "success": True,
                "message": "My orders fetched successfully.",
                "count": len(data),
                "data": data
            }, status=status.HTTP_200_OK)

        except Exception:
            logger.exception("Failed to fetch my orders")

            return Response({
                "success": False,
                "message": "Failed to fetch orders."
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            
class MyOrderDetailAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user
        order_id = request.data.get("order_id")

        if not order_id:
            return Response(
                {
                    "success": False,
                    "message": "order_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            order = (
                ShipOrder.objects
                .filter(
                    id=order_id,
                    user=user
                )
                .select_related(
                    "company",
                    "product",
                    "address"
                )
                .prefetch_related(
                    "shipment"
                )
                .first()
            )

            if not order:
                return Response(
                    {
                        "success": False,
                        "message": "Order not found."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # --------------------------------
            # Shipment
            # --------------------------------

            shipment = getattr(
                order,
                "shipment",
                None
            )

            # --------------------------------
            # Cancellation
            # --------------------------------

            can_cancel = False

            if order.status not in [
                "CANCELLED",
                "DELIVERED",
                "COMPLETED"
            ]:

                if shipment:

                    if shipment.status not in [
                        "ORDER_CANCELLED",
                        "CANCELLED",
                        "DELIVERED"
                    ]:
                        can_cancel = True

                else:
                    can_cancel = True

            # --------------------------------
            # Shipment Data
            # --------------------------------

            shipment_data = None

            if shipment:

                shipment_data = {
                    "shipment_id": shipment.shipment_id,

                    "shiprocket_order_id":
                        shipment.shiprocket_order_id,

                    "awb_code":
                        shipment.awb_code,

                    "courier_company":
                        shipment.courier_company,

                    "tracking_url":
                        shipment.tracking_url,

                    "shipping_charge":
                        shipment.shipping_charge,

                    "pickup_status":
                        shipment.pickup_status,

                    "status":
                        shipment.status,

                    "label_url":
                        shipment.label_url,

                    "manifest_url":
                        shipment.manifest_url,

                    "tracking_data":
                        shipment.tracking_data
                }

            # --------------------------------
            # Order Detail
            # --------------------------------

            data = {

                "order_id": order.id,

                "order_number":
                    order.order_number,

                # Company
                "company": {

                    "id":
                        order.company.id
                        if order.company else None,

                    "name":
                        order.company.name
                        if order.company else None
                },

                # Product
                "product": {

                    "id":
                        order.product.id
                        if order.product else None,

                    "name":
                        order.product.name
                        if order.product else None,
                        
                    "thumbnail_s3_key": 
                        (
                         order.product.thumbnail_s3_key
                         if order.product
                         and order.product.thumbnail_s3_key
                         else None
                        ),    

                    "quantity":
                        order.quantity
                },

                # Address
                "address": {
                    "id": order.address.id
                    if order.address else None,

                    "name": (
                        order.address.full_name
                        if order.address
                        else None
                    ),

                    "address": (
                        order.address.address_line1
                        if order.address
                        else None
                    ),

                    "address_line2": (
                        order.address.address_line2
                        if order.address
                        else None
                    ),

                    "city": (
                        order.address.city
                        if order.address
                        else None
                    ),

                    "state": (
                        order.address.state
                        if order.address
                        else None
                    ),

                    "pincode": (
                        order.address.pincode
                        if order.address
                        else None
                    ),

                    "mobile": (
                        order.address.mobile_no
                        if order.address
                        else None
                    )
                },
                # Amount
                "price":
                    order.subtotal,

                "subtotal":
                    order.subtotal,

                "shipping_charge":
                    order.shipping_charge,

                "tax_amount":
                    order.tax_amount,

                "discount_amount":
                    order.discount_amount,

                "total_amount":
                    order.total_amount,

                # Payment
                "payment_method":
                    order.payment_method,

                "payment_status":
                    order.payment_status,

                # Status
                "status":
                    order.status,

                "can_cancel":
                    can_cancel,
                "delivered_date":
                    order.delivered_date,
                # Shipment
                "shipment":
                    shipment_data,

                # Other
                "notes":
                    order.notes,
                    
                "delivered_date":
                    order.delivered_date,    

                "created_at":
                    order.created_at,

                "updated_at":
                    order.updated_at
            }

            return Response(
                {
                    "success": True,

                    "message":
                        "Order details fetched successfully.",

                    "data": data
                },

                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,

                    "message":
                        "Failed to fetch order details.",

                    "error":
                        str(e)
                },

                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
                               


from decimal import Decimal, InvalidOperation
import logging

from django.db import transaction
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

logger = logging.getLogger(__name__)


class MultiCompanyCheckoutAPIView(APIView):
    """Create one buyer checkout and one local ShipOrder per company."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        items = request.data.get("items")
        address_id = request.data.get("address_id")
        payment_method = str(request.data.get("payment_method", "COD")).upper()
        if not isinstance(items, list) or not items:
            return Response({"success": False, "message": "items must be a non-empty list of product_id and quantity."}, status=400)
        if not address_id or payment_method not in ("COD", "PREPAID"):
            return Response({"success": False, "message": "address_id and valid payment_method (COD or PREPAID) are required."}, status=400)
        try:
            address = Address.objects.get(id=address_id, user=request.user)
        except Address.DoesNotExist:
            return Response({"success": False, "message": "Address not found."}, status=404)

        quantities = {}
        try:
            for row in items:
                product_id = int(row["product_id"])
                quantity = int(row["quantity"])
                if quantity < 1:
                    raise ValueError
                quantities[product_id] = quantities.get(product_id, 0) + quantity
        except (KeyError, TypeError, ValueError):
            return Response({"success": False, "message": "Each item needs a valid product_id and positive integer quantity."}, status=400)

        products = list(Product.objects.select_related("company").filter(id__in=quantities, is_active=True))
        if len(products) != len(quantities):
            return Response({"success": False, "message": "One or more products were not found or are inactive."}, status=404)
        grouped = {}
        for product in products:
            if not product.company or not product.company.pincode or not product.company.pickup_location:
                return Response({"success": False, "message": f"Company pickup details are incomplete for product {product.id}."}, status=400)
            if not address.pincode:
                return Response({"success": False, "message": "Delivery address pincode is missing."}, status=400)
            grouped.setdefault(product.company_id, []).append((product, quantities[product.id]))

        # Quote each seller separately because each uses its own pickup location.
        prepared = []
        grand_subtotal = Decimal("0.00")
        grand_shipping = Decimal("0.00")
        try:
            for company_id, company_items in grouped.items():
                company = company_items[0][0].company
                subtotal = Decimal("0.00")
                for product, quantity in company_items:
                    price = Decimal(str(product.final_price if product.final_price is not None else product.price))
                    subtotal += price * quantity
                package = calculate_package_dimensions(company_items)
                if min(package.values()) <= 0:
                    raise ValueError(f"Valid package dimensions and weight are required for {company.name}.")
                quote = ShiprocketService.check_serviceability(
                    pickup_pincode=company.pincode, delivery_pincode=address.pincode,
                    weight=package["weight"], length=package["length"],
                    breadth=package["breadth"], height=package["height"],
                    cod=(payment_method == "COD"),
                )
                surface_couriers, courier = select_surface_courier(quote)
                if not courier:
                    raise ValueError(f"No surface courier is available for {company.name} pickup location.")
                shipping = calculate_courier_charge(
                    courier,
                    cod=(payment_method == "COD"),
                )
                prepared.append({"company": company, "items": company_items, "subtotal": subtotal,
                                "shipping": shipping, "package": package, "courier": courier})
                grand_subtotal += subtotal
                grand_shipping += shipping
        except (ValueError, TypeError, InvalidOperation) as exc:
            return Response({"success": False, "message": str(exc)}, status=400)
        except Exception:
            logger.exception("Multi-company shipping quote failed")
            return Response({"success": False, "message": "Unable to calculate shipping for all company orders."}, status=502)

        checkout_number = "QNXC" + uuid.uuid4().hex[:12].upper()
        orders_data = []
        try:
            with transaction.atomic():
                reserve_stock(quantities, products)
                checkout = ShipCheckout.objects.create(
                    checkout_number=checkout_number, user=request.user, address=address,
                    payment_method=payment_method, subtotal=grand_subtotal,
                    shipping_charge=grand_shipping, total_amount=grand_subtotal + grand_shipping,
                )
                for group in prepared:
                    company = group["company"]
                    order_number = "QNX" + uuid.uuid4().hex[:12].upper()
                    first_product, first_quantity = group["items"][0]
                    group_total = group["subtotal"] + group["shipping"]
                    order = ShipOrder.objects.create(
                        checkout=checkout, order_number=order_number, user=request.user,
                        company=company, product=first_product, address=address,
                        quantity=first_quantity, payment_method=payment_method,
                        payment_status=False, subtotal=group["subtotal"],
                        shipping_charge=group["shipping"], courier_id=group["courier"].get("courier_company_id"),
                        courier_name=group["courier"].get("courier_name"),
                        total_amount=group_total, status="PENDING",
                        notes=request.data.get("notes", ""),
                        stock_reserved=True,
                    )
                    for product, quantity in group["items"]:
                        price = Decimal(str(product.final_price if product.final_price is not None else product.price))
                        ShipOrderItem.objects.create(order=order, product=product, quantity=quantity,
                                                     price=price, total=price * quantity)
                    orders_data.append({"order_id": order.id, "order_number": order.order_number,
                                        "company": company.name, "pickup_location": company.pickup_location,
                                        "subtotal": str(group["subtotal"]), "shipping_charge": str(group["shipping"]),
                                        "total_amount": str(group_total),
                                        "items": [{"product_id": p.id, "name": p.name, "quantity": q}
                                                for p, q in group["items"]]})
        except InsufficientStock as exc:
            return Response({"success": False, "message": str(exc),
                             "product_id": exc.product.id,
                             "available_stock": exc.available}, status=409)
        except Exception:
            logger.exception("Multi-company checkout persistence failed")
            return Response(
                {"success": False, "message": "Checkout could not be saved. No orders were created."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        # Both COD and PREPAID wait for admin confirmation before Shiprocket.
        shipment_results = []

        return Response({"success": True, "message": "Checkout created.",
                        "data": {"checkout_id": checkout.id, "checkout_number": checkout.checkout_number,
                                "payment_method": payment_method, "subtotal": str(checkout.subtotal),
                                "shipping_charge": str(checkout.shipping_charge),
                                "total_amount": str(checkout.total_amount), "orders": orders_data,
                                "payment_status": checkout.payment_status,
                                "shipments": shipment_results}}, status=201)


class ShipCheckoutDetailAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        checkout_id = request.data.get("checkout_id")
        if not checkout_id:
            return Response({"success": False, "message": "checkout_id is required."}, status=400)
        try:
            checkout = ShipCheckout.objects.prefetch_related(
                "orders__itemss__product", "orders__shipment"
            ).get(id=checkout_id, user=request.user)
        except ShipCheckout.DoesNotExist:
            return Response({"success": False, "message": "Checkout not found."}, status=404)
        orders = []
        for order in checkout.orders.all().order_by("id"):
            shipment = getattr(order, "shipment", None)
            orders.append({
                "order_id": order.id,
                "order_number": order.order_number,
                "company": order.company.name,
                "pickup_location": order.company.pickup_location,
                "status": order.status,
                "admin_confirmed": order.admin_confirmed,
                "admin_confirmed_at": order.admin_confirmed_at,
                "subtotal": str(order.subtotal),
                "shipping_charge": str(order.shipping_charge),
                "total_amount": str(order.total_amount),
                "items": [{"product_id": item.product_id, "name": item.product.name,
                           "quantity": item.quantity, "unit_price": str(item.price),
                           "total": str(item.total)} for item in order.itemss.all()],
                "shipment": ({"shipment_id": shipment.shipment_id, "awb_code": shipment.awb_code,
                              "tracking_url": shipment.tracking_url, "status": shipment.status}
                             if shipment else None),
            })
        return Response({"success": True, "data": {
            "checkout_id": checkout.id, "checkout_number": checkout.checkout_number,
            "payment_method": checkout.payment_method, "payment_status": checkout.payment_status,
            "subtotal": str(checkout.subtotal), "shipping_charge": str(checkout.shipping_charge),
            "total_amount": str(checkout.total_amount), "orders": orders,
        }})


def get_numeric_value(value, default=0.0):
    if value is None or str(value).strip() == "":
        return default

    try:
        return float(str(value).strip().split()[0])
    except (ValueError, TypeError, IndexError):
        raise ValueError(f"Invalid numeric value: {value}")


def get_shiprocket_data(response):
    """
    ShiprocketService response मधून actual data काढतो.
    """
    if not isinstance(response, dict):
        return {}

    data = response.get("data", response)

    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]

    return data if isinstance(data, dict) else {}


def get_shiprocket_error(response):
    if not isinstance(response, dict):
        return str(response)

    data = response.get("data", {})

    if isinstance(data, dict):
        return (
            data.get("message")
            or data.get("error")
            or response.get("message")
            or response.get("error")
            or "Shiprocket request failed."
        )

    return (
        response.get("message")
        or response.get("error")
        or "Shiprocket request failed."
    )


class CreateShipOrderAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user

        product_id = request.data.get("product_id")
        address_id = request.data.get("address_id")
        payment_method = str(
            request.data.get("payment_method", "COD")
        ).upper()
        cod = payment_method == "COD"
        notes = request.data.get("notes", "")

        # ============================================
        # 1. VALIDATION
        # ============================================

        try:
            quantity = int(request.data.get("quantity", 1))
        except (ValueError, TypeError):
            return Response({
                "success": False,
                "message": "Invalid quantity."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not product_id or not address_id:
            return Response({
                "success": False,
                "message": "product_id and address_id are required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if quantity <= 0:
            return Response({
                "success": False,
                "message": "Quantity must be greater than 0."
            }, status=status.HTTP_400_BAD_REQUEST)

        if payment_method not in ["COD", "PREPAID"]:
            return Response({
                "success": False,
                "message": "Invalid payment method. Use COD or PREPAID."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            product = Product.objects.select_related(
                "company"
            ).get(id=product_id, is_active=True)

        except Product.DoesNotExist:
            return Response({
                "success": False,
                "message": "Product not found."
            }, status=status.HTTP_404_NOT_FOUND)

        try:
            address = Address.objects.get(
                id=address_id,
                user=user
            )

        except Address.DoesNotExist:
            return Response({
                "success": False,
                "message": "Address not found."
            }, status=status.HTTP_404_NOT_FOUND)

        company = product.company

        if not company:
            return Response({
                "success": False,
                "message": "Company not found."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not company.pincode:
            return Response({
                "success": False,
                "message": "Company pickup pincode missing."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not address.pincode:
            return Response({
                "success": False,
                "message": "Delivery address pincode missing."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not company.pickup_location:
            return Response({
                "success": False,
                "message": "Shiprocket pickup location missing."
            }, status=status.HTTP_400_BAD_REQUEST)


# ============================================
# 2. PRODUCT PRICE AND PACKAGE DIMENSIONS
# ============================================

        try:
            price = Decimal(str(
                product.final_price
                if product.final_price is not None
                else product.price
            ))

            subtotal = price * quantity

            # Use the shared package estimator.
            # Weight = product weight * quantity
            # Length and breadth = product footprint
            # Height = product height * quantity

            package = calculate_package_dimensions([
                (product, quantity)
            ])

            weight = package["weight"]
            length = package["length"]
            breadth = package["breadth"]
            height = package["height"]

            if min(weight, length, breadth, height) <= 0:
                return Response({
                    "success": False,
                    "message": (
                        "Product dimensions and weight "
                        "must be greater than zero."
                    )
                }, status=status.HTTP_400_BAD_REQUEST)

        except (ValueError, TypeError, InvalidOperation) as exc:
            return Response({
                "success": False,
                "message": f"Invalid product price or dimensions: {str(exc)}"
            }, status=status.HTTP_400_BAD_REQUEST)

        # ============================================
        # 3. SHIPROCKET SERVICEABILITY
        # ============================================

        try:
            shipping_response = ShiprocketService.check_serviceability(
                pickup_pincode=company.pincode,
                delivery_pincode=address.pincode,
                weight=weight,
                length=length,
                breadth=breadth,
                height=height,
                cod=cod
            )

            available_couriers = (
                shipping_response.get("data") or {}
            ).get("available_courier_companies") or []

            if not available_couriers:
                return Response({
                    "success": False,
                    "message": "No courier available for selected pincodes."
                }, status=status.HTTP_400_BAD_REQUEST)

            # Existing logic: first available courier
            courier = available_couriers[0]

            courier_id = courier.get("courier_company_id")
            courier_name = courier.get("courier_name")

            if not courier_id:
                return Response({
                    "success": False,
                    "message": "Courier ID not available."
                }, status=status.HTTP_400_BAD_REQUEST)

            freight_charge = Decimal(
                str(courier.get("freight_charge") or 0)
            )

            cod_charge = Decimal(
                str(courier.get("cod_charges") or 0)
            )

            shipping_charge = freight_charge

            if cod:
                shipping_charge += cod_charge

        except Exception:
            logger.exception("Shiprocket serviceability failed")

            return Response({
                "success": False,
                "message": "Unable to check shipping serviceability."
            }, status=status.HTTP_502_BAD_GATEWAY)

        # ============================================
        # 4. CALCULATE TOTAL
        # ============================================

        tax_amount = Decimal("0.00")
        discount_amount = Decimal("0.00")

        total_amount = (
            subtotal
            + shipping_charge
            + tax_amount
            - discount_amount
        )

        # ============================================
        # 5. CREATE LOCAL ORDER + ITEM
        # ============================================

        try:
            with transaction.atomic():

                order_number = "QNX" + str(
                    random.randint(100000, 999999)
                )

                while ShipOrder.objects.filter(
                    order_number=order_number
                ).exists():
                    order_number = "QNX" + str(
                        random.randint(100000, 999999)
                    )

                order = ShipOrder.objects.create(
                    order_number=order_number,
                    user=user,
                    company=company,
                    product=product,
                    address=address,
                    quantity=quantity,
                    payment_method=payment_method,
                    payment_status=False,
                    subtotal=subtotal,
                    shipping_charge=shipping_charge,
                    courier_id=courier_id,
                    courier_name=courier_name,
                    tax_amount=tax_amount,
                    discount_amount=discount_amount,
                    total_amount=total_amount,
                    status="PENDING",
                    notes=notes
                )

                ShipOrderItem.objects.create(
                    order=order,
                    product=product,
                    quantity=quantity,
                    price=price,
                    total=subtotal
                )

        except Exception:
            logger.exception("Local order creation failed")

            return Response({
                "success": False,
                "message": "Unable to create local order."
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # ============================================
        # 6. CREATE SHIPROCKET ORDER
        # ============================================
        # ============================================
        # PREPAID PAYMENT VERIFICATION
        # ============================================

        return Response({
                "success": True,
                "message": "Order created and awaiting admin confirmation before Shiprocket processing.",
                "data": {
                    "order_id": order.id,
                    "order_number": order.order_number,
                    "payment_method": order.payment_method,
                    "payment_status": order.payment_status,
                    "total_amount": str(order.total_amount),
                    "status": order.status,
                    "shiprocket_created": False,
                    "admin_confirmed": order.admin_confirmed
                }
            }, status=status.HTTP_201_CREATED)

        # Legacy inline Shiprocket code below is retained for history; the
        # response above ensures every single-order checkout waits for admin.

        payload = {
            "order_id": order.order_number,
            "order_date": timezone.localtime(
                order.created_at
            ).strftime("%Y-%m-%d %H:%M"),

            "pickup_location": company.pickup_location,

            "billing_customer_name": address.full_name,
            "billing_last_name": "",
            "billing_address": address.address_line1,
            "billing_address_2": address.address_line2 or "",
            "billing_city": address.city,
            "billing_pincode": address.pincode,
            "billing_state": address.state,
            "billing_country": "India",
            "billing_email": user.email or "",
            "billing_phone": address.mobile_no,

            "shipping_is_billing": True,

            "order_items": [{
                "name": product.name,
                "sku": product.product_code or str(product.id),
                "units": quantity,
                "selling_price": str(price)
            }],

            "payment_method": payment_method,
            "sub_total": str(subtotal),
            "shipping_charges": float(shipping_charge),
           
            "length": length,
            "breadth": breadth,
            "height": height,
            "weight": weight
        }

        # COD amount includes shipping charge and adjustments.
        # Verify Shiprocket account's expected COD collection amount.
        if cod:
            payload["cod_amount"] = str(total_amount)

        try:
            shiprocket_response = ShiprocketService.create_order(
                payload
            )

        except Exception:
            logger.exception(
                "Shiprocket create order failed: %s",
                order.order_number
            )

            return Response({
                "success": False,
                "message": "Local order created, but Shiprocket order creation failed. Check Shiprocket before retrying.",
                "order_id": order.id,
                "order_number": order.order_number,
                "stage": "SHIPROCKET_CREATE_FAILED"
            }, status=status.HTTP_502_BAD_GATEWAY)

        if (
            str(shiprocket_response.get("status_code")) != "1"
            or not shiprocket_response.get("shipment_id")
        ):
            return Response({
                "success": False,
                "message": "Shiprocket order creation not confirmed.",
                "order_id": order.id,
                "order_number": order.order_number,
                "stage": "SHIPROCKET_CREATE_FAILED",
                "shiprocket_response": shiprocket_response
            }, status=status.HTTP_502_BAD_GATEWAY)

        # ============================================
        # 7. SAVE SHIPROCKET SHIPMENT
        # ============================================

        shipment, _ = Shipment.objects.get_or_create(
            order=order
        )

        shipment.shiprocket_order_id = str(
            shiprocket_response.get("order_id") or ""
        )

        shipment.shipment_id = str(
            shiprocket_response["shipment_id"]
        )

        shipment.awb_code = (
            shiprocket_response.get("awb_code") or ""
        )

        shipment.courier_company = courier_name or ""
        shipment.shipping_charge = shipping_charge
        shipment.status = "NEW"
        shipment.save()

        order.status = "CONFIRMED"
        order.save(update_fields=["status", "updated_at"])

        # ============================================
        # 8. AUTOMATIC AWB ASSIGNMENT
        # ============================================

        try:
            awb_response = ShiprocketService.assign_awb(
                shipment_id=shipment.shipment_id,
                courier_company_id=order.courier_id
            )

        except Exception:
            logger.exception(
                "AWB assignment error for shipment %s",
                shipment.shipment_id
            )

            return Response({
                "success": False,
                "message": "Order created successfully, but AWB assignment failed.",
                "order_id": order.id,
                "order_number": order.order_number,
                "shiprocket_order_id": shipment.shiprocket_order_id,
                "shipment_id": shipment.shipment_id,
                "awb_code": shipment.awb_code,
                "stage": "AWB_ASSIGN_FAILED",
                "retry_required": True
            }, status=status.HTTP_502_BAD_GATEWAY)

        # ============================================
        # 9. EXTRACT AWB RESPONSE
        # ============================================

        if str(awb_response.get("awb_assign_status")) != "1":
            return Response({
                "success": False,
                "message": "Shiprocket order created, but AWB was not assigned.",
                "order_id": order.id,
                "order_number": order.order_number,
                "shipment_id": shipment.shipment_id,
                "awb_code": shipment.awb_code,
                "stage": "AWB_ASSIGN_FAILED",
                "retry_required": True,
                "awb_response": awb_response
            }, status=status.HTTP_502_BAD_GATEWAY)

        awb_data = awb_response.get("response") or {}

        if isinstance(awb_data, dict):
            awb_data = awb_data.get("data", awb_data)

        if not isinstance(awb_data, dict):
            awb_data = {}

        awb_code = awb_data.get("awb_code")

        if not awb_code:
            return Response({
                "success": False,
                "message": "AWB assignment reported success but no AWB code was returned. Verify shipment status.",
                "order_id": order.id,
                "shipment_id": shipment.shipment_id,
                "stage": "AWB_VERIFICATION_REQUIRED",
                "retry_required": False,
                "awb_response": awb_response
            }, status=status.HTTP_502_BAD_GATEWAY)

        assigned_courier_id = awb_data.get(
            "courier_company_id"
        )

        assigned_courier_name = (
            awb_data.get("courier_name")
            or order.courier_name
        )

        freight_charges = awb_data.get(
            "freight_charges"
        )

        # ============================================
        # 10. SAVE AWB + COURIER DETAILS
        # ============================================

        try:
            with transaction.atomic():

                shipment.awb_code = str(awb_code)
                shipment.courier_company = assigned_courier_name
                shipment.status = "AWB_ASSIGNED"

                if freight_charges is not None:
                    shipment.shipping_charge = Decimal(
                        str(freight_charges)
                    )

                shipment.save()

                if assigned_courier_id:
                    order.courier_id = assigned_courier_id

                if assigned_courier_name:
                    order.courier_name = assigned_courier_name

                # Preserve customer-facing shipping_charge
                # and total_amount calculated at checkout.
                order.save(update_fields=[
                    "courier_id",
                    "courier_name",
                    "updated_at"
                ])

        except Exception:
            logger.exception(
                "Failed to save assigned AWB %s",
                awb_code
            )

            return Response({
                "success": False,
                "message": "AWB assigned by Shiprocket, but local saving failed. Reconcile shipment before retrying.",
                "order_id": order.id,
                "shipment_id": shipment.shipment_id,
                "awb_code": str(awb_code),
                "stage": "AWB_SAVE_FAILED"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # ============================================
        # 11. FINAL SUCCESS RESPONSE
        # ============================================

        return Response({
            "success": True,
            "message": "Order created and AWB assigned successfully.",

            "data": {
                "order_id": order.id,
                "order_number": order.order_number,

                "company": company.name,
                "product": product.name,
                "quantity": order.quantity,

                "price": str(price),
                "subtotal": str(order.subtotal),
                "shipping_charge": str(order.shipping_charge),
                "tax": str(order.tax_amount),
                "discount": str(order.discount_amount),
                "total_amount": str(order.total_amount),

                "payment_method": order.payment_method,
                "payment_status": order.payment_status,
                "status": order.status,

                "courier_id": order.courier_id,
                "courier_name": order.courier_name,

                "shipment": {
                    "id": shipment.id,
                    "shiprocket_order_id": shipment.shiprocket_order_id,
                    "shipment_id": shipment.shipment_id,
                    "awb_code": shipment.awb_code,
                    "courier_company": shipment.courier_company,
                    "shipping_charge": str(
                        shipment.shipping_charge
                    ),
                    "status": shipment.status
                },

                "created_at": order.created_at
            }
        }, status=status.HTTP_201_CREATED)


class ShipOrderListCompanyAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        try:

            # =====================================================
            # LOGGED-IN USER CHYA COMPANY CHE ORDERS
            # =====================================================

            orders = ShipOrder.objects.select_related(
                "user",
                "company",
                "product",
                "address",
                "shipment"
                
            ).filter(
                company__user=request.user
            ).order_by("-created_at")

            data = []

            for order in orders:

                data.append({

                    # =================================================
                    # ORDER
                    # =================================================

                    "order_id": order.id,

                    "order_number": order.order_number,
                    
                    # In your response data
                    "shipment_id": order.shipment.shipment_id if hasattr(order, 'shipment') else None,

                    # =================================================
                    # USER
                    # =================================================

                    "user": {
                        "id": order.user.id
                        if order.user else None,

                        "name": order.user.name
                        if order.user else None,

                        "phone_number": order.user.phone_number
                        if order.user else None,

                        "email": order.user.email
                        if order.user else None,
                    },

                    # =================================================
                    # COMPANY
                    # =================================================

                    "company": {
                        "id": order.company.id
                        if order.company else None,

                        "name": order.company.name
                        if order.company else None,

                        "owner_name": order.company.owner_name
                        if order.company else None,

                        "phone_number": order.company.phone_number
                        if order.company else None,

                        "email": order.company.email
                        if order.company else None,

                        "address": order.company.address
                        if order.company else None,
                    },

                    # =================================================
                    # PRODUCT
                    # =================================================

                    "product": {
                        "id": order.product.id
                        if order.product else None,

                        "name": order.product.name
                        if order.product else None,

                        "price": order.product.price
                        if order.product else 0,

                        "final_price": (
                            order.product.final_price
                            if order.product
                            and order.product.final_price is not None
                            else None
                        ),

                        "stock_quantity": (
                            order.product.stock_quantity
                            if order.product
                            else 0
                        ),

                        "thumbnail_s3_key": (
                            order.product.thumbnail_s3_key
                            if order.product
                            else None
                        ),
                    },

                    # =================================================
                    # ADDRESS
                    # =================================================

                    "address": {
                        "id": order.address.id
                        if order.address else None,

                        "full_name": order.address.full_name
                        if order.address else None,

                        "mobile_no": order.address.mobile_no
                        if order.address else None,

                        "address_line1": (
                            order.address.address_line1
                            if order.address
                            else None
                        ),

                        "city": (
                            order.address.city
                            if order.address
                            else None
                        ),

                        "state": (
                            order.address.state
                            if order.address
                            else None
                        ),

                        "pincode": (
                            order.address.pincode
                            if order.address
                            else None
                        ),
                    },

                    # =================================================
                    # ORDER AMOUNT
                    # =================================================

                    "quantity": order.quantity,

                    "price": (
                        order.product.final_price
                        if order.product
                        and order.product.final_price is not None
                        else order.product.price
                        if order.product
                        else 0
                    ),

                    "subtotal": order.subtotal,

                    "shipping_charge": order.shipping_charge,

                    "tax": order.tax_amount,

                    "discount": order.discount_amount,

                    "total_amount": order.total_amount,

                    # =================================================
                    # PAYMENT / STATUS
                    # =================================================

                    "payment_method": order.payment_method,

                    "payment_status": order.payment_status,

                    "status": order.status,

                    "notes": order.notes,

                    "created_at": order.created_at,
                })

            return Response(
                {
                    "success": True,
                    "message": "Company orders fetched successfully.",
                    "count": len(data),
                    "data": data
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
class ShipOrderListAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        role_name = getattr(getattr(request.user, "role", None), "role_name", "")
        if not (request.user.is_staff or request.user.is_superuser or str(role_name).lower() == "admin"):
            return Response({"success": False, "message": "Admin access required."}, status=status.HTTP_403_FORBIDDEN)

        try:

            orders = ShipOrder.objects.select_related(
                "user",
                "company",
                "product",
                "address"
            ).filter(
                Q(payment_method="COD") |
                Q(payment_method="PREPAID", payment_status=True)
            ).order_by("-created_at")

            data = []

            for order in orders:

                data.append({

                    # =========================
                    # ORDER
                    # =========================

                    "order_id": order.id,

                    "order_number": order.order_number,
                    "admin_confirmed": order.admin_confirmed,
                    "admin_confirmed_at": order.admin_confirmed_at,
                    "admin_review_note": order.admin_review_note,

                    # =========================
                    # USER
                    # =========================

                    "user": {
                        "id": order.user.id
                        if order.user else None,

                        "name": order.user.name
                        if order.user else None,

                        "phone_number": order.user.phone_number
                        if order.user else None,

                        "email": order.user.email
                        if order.user else None,
                    },

                    # =========================
                    # COMPANY
                    # =========================

                    "company": {
                        "id": order.company.id
                        if order.company else None,

                        "name": order.company.name
                        if order.company else None,

                        "owner_name": order.company.owner_name
                        if order.company else None,

                        "phone_number": order.company.phone_number
                        if order.company else None,

                        "email": order.company.email
                        if order.company else None,

                        "address": order.company.address
                        if order.company else None,
                    },

                    # =========================
                    # PRODUCT
                    # =========================

                    "product": {
                        "id": order.product.id
                        if order.product else None,

                        "name": order.product.name
                        if order.product else None,

                        "price": order.product.price
                        if order.product else 0,

                        "final_price": order.product.final_price
                        if order.product
                        and order.product.final_price is not None
                        else None,

                        "stock_quantity": order.product.stock_quantity
                        if order.product else 0,

                        "thumbnail_s3_key":
                            order.product.thumbnail_s3_key
                            if order.product
                            else None,
                    },

                    # =========================
                    # ADDRESS
                    # =========================

                    "address": {
                        "id": order.address.id
                        if order.address else None,

                        "full_name": order.address.full_name
                        if order.address else None,

                        "mobile_no": order.address.mobile_no
                        if order.address else None,

                        "address_line1":
                            order.address.address_line1
                            if order.address else None,

                        "city": order.address.city
                        if order.address else None,

                        "state": order.address.state
                        if order.address else None,

                        "pincode": order.address.pincode
                        if order.address else None,
                    },

                    # =========================
                    # ORDER AMOUNT
                    # =========================

                    "quantity": order.quantity,

                    "price":
                        order.product.final_price
                        if order.product
                        and order.product.final_price is not None
                        else order.product.price
                        if order.product
                        else 0,

                    "subtotal": order.subtotal,

                    "shipping_charge": order.shipping_charge,

                    "tax": order.tax_amount,

                    "discount": order.discount_amount,

                    "total_amount": order.total_amount,

                    # =========================
                    # PAYMENT / STATUS
                    # =========================

                    "payment_method":
                        order.payment_method,

                    "payment_status":
                        order.payment_status,

                    "status":
                        order.status,

                    "notes":
                        order.notes,

                    "created_at":
                        order.created_at,
                })

            return Response(
                {
                    "success": True,
                    "message": "Orders fetched successfully.",
                    "count": len(data),
                    "data": data
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from shiprocket.models import ShipOrder, Shipment
from state.services.shiprocket import ShiprocketService



class ShiprocketCreateOrderAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # The order row stays locked until the Shiprocket call and the local
        # save finish, so two admin requests cannot both create the order.
        with transaction.atomic():
            return self._create_locked(request)

    def _create_locked(self, request):

        # -------------------------------
        # Admin Permission
        # -------------------------------
        role_name = getattr(
            getattr(request.user, "role", None),
            "role_name",
            ""
        )

        if not (
            request.user.is_staff
            or request.user.is_superuser
            or str(role_name).lower() == "admin"
        ):
            return Response(
                {
                    "success": False,
                    "message": "Admin access required."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        order_id = request.data.get("order_id")

        if not order_id:
            return Response(
                {
                    "success": False,
                    "message": "order_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # -------------------------------
        # Get Order
        # -------------------------------
        try:
            order = ShipOrder.objects.select_for_update().get(
                id=order_id
            )

        except ShipOrder.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": "Order not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        return create_shiprocket_order_for_order(order, request.user)


def create_shiprocket_order_for_order(order, confirmed_by=None):
    """Create the Shiprocket order for a locked ShipOrder and mark it confirmed.

    Shared by the admin endpoint (``confirmed_by`` = the admin) and the
    automatic PREPAID flow after payment (``confirmed_by`` = None). The caller
    must hold ``select_for_update`` on ``order`` inside a transaction.
    Returns a DRF Response: 201 on success, otherwise an error response.
    """
    # -------------------------------
    # Payment Verification
    # -------------------------------
    if (
        order.payment_method == "PREPAID"
        and not order.payment_status
    ):
        return Response(
            {
                "success": False,
                "message": (
                    "Payment must be verified before "
                    "admin order confirmation."
                )
            },
            status=status.HTTP_409_CONFLICT
        )

    if order.admin_confirmed:
        return Response(
            {
                "success": False,
                "message": "Order is already admin-confirmed."
            },
            status=status.HTTP_409_CONFLICT
        )

    if Shipment.objects.filter(
        order=order
    ).exclude(shipment_id__isnull=True).exclude(shipment_id="").exists():
        return Response(
            {
                "success": False,
                "message": (
                    "A Shiprocket shipment already exists for this "
                    "order. Reconcile it instead of creating another."
                )
            },
            status=status.HTTP_409_CONFLICT
        )

    company = order.company
    address = order.address

    # -------------------------------
    # Get Order Items
    # -------------------------------
    order_items = list(
        order.itemss.select_related("product").all()
    )

    if not order_items:
        return Response(
            {
                "success": False,
                "message": "Order items not found."
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    # -------------------------------
    # Calculate Package Dimensions
    # Using Shared Package Estimator
    # -------------------------------
    package_items = [
        (item.product, item.quantity)
        for item in order_items
    ]

    try:
        dimensions = calculate_package_dimensions(
            package_items
        )

    except (TypeError, ValueError, AttributeError) as e:
        return Response(
            {
                "success": False,
                "message": (
                    f"Invalid order package dimensions: {str(e)}"
                )
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    required_dimensions = [
        "length",
        "breadth",
        "height",
        "weight"
    ]

    try:
        if any(
            float(dimensions[key]) <= 0
            for key in required_dimensions
        ):
            raise ValueError(
                "Package dimensions and weight must be greater than zero."
            )

    except (KeyError, TypeError, ValueError):
        return Response(
            {
                "success": False,
                "message": (
                    "Order package dimensions and weight "
                    "must be valid and greater than zero."
                )
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    # -------------------------------
    # Prepare Shiprocket Order Items
    # -------------------------------
    shiprocket_items = []

    for item in order_items:

        item_product = item.product

        item_payload = {
            "name": item_product.name,
            "sku": (
                item_product.product_code
                or str(item_product.id)
            ),
            "units": item.quantity,
            "selling_price": str(item.price),
        }

        if item_product.GST_percent is not None:
            item_payload["tax"] = float(
                item_product.GST_percent
            )

        if item_product.HSN_code:
            item_payload["hsn"] = item_product.HSN_code

        shiprocket_items.append(item_payload)

    # -------------------------------
    # Prepare Shiprocket Payload
    # -------------------------------
    payload = {
        "order_id": order.order_number,

        "order_date": timezone.localtime(
            order.created_at
        ).strftime(
            "%Y-%m-%d %H:%M"
        ),

        "pickup_location": company.pickup_location,

        "billing_customer_name": address.full_name,
        "billing_last_name": "",

        "billing_address": address.address_line1,
        "billing_address_2": address.address_line2 or "",

        "billing_city": address.city,
        "billing_pincode": address.pincode,
        "billing_state": address.state,
        "billing_country": "India",

        "billing_email": (
            order.user.email if order.user else ""
        ),

        "billing_phone": address.mobile_no,

        "shipping_is_billing": True,

        "order_items": shiprocket_items,

        "payment_method": order.payment_method,

        "sub_total": str(order.subtotal),

        "shipping_charges": float(order.shipping_charge),

        **dimensions,
    }

    if order.payment_method == "COD":
        payload["cod_amount"] = str(order.total_amount)

    # Do not log the payload: it holds the buyer's name, phone and address.
    logger.info("Creating Shiprocket order %s", order.order_number)

    # -------------------------------
    # Create Shiprocket Order
    # -------------------------------
    try:
        response = ShiprocketService.create_order(payload)

        logger.info(
            "Shiprocket create-order result for %s: status_code=%s shipment_id=%s",
            order.order_number,
            response.get("status_code") if isinstance(response, dict) else None,
            response.get("shipment_id") if isinstance(response, dict) else None,
        )

    except Exception as e:
        return Response(
            {
                "success": False,
                "message": str(e)
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    if not isinstance(response, dict):
        return Response(
            {
                "success": False,
                "message": "Invalid response received from Shiprocket."
            },
            status=status.HTTP_502_BAD_GATEWAY
        )

    # -------------------------------
    # Check Shiprocket Response
    # -------------------------------
    shiprocket_success = (
        str(response.get("status_code")) == "1"
        and bool(response.get("shipment_id"))
    )

    if not shiprocket_success:
        return Response(
            {
                "success": False,
                "message": "Shiprocket order creation failed.",
                "shiprocket_response": response
            },
            status=status.HTTP_502_BAD_GATEWAY
        )

    # -------------------------------
    # Save Local Order and Shipment
    # -------------------------------
    try:

        order.status = "CONFIRMED"
        order.admin_confirmed = True
        order.admin_confirmed_at = timezone.now()
        order.admin_confirmed_by = confirmed_by

        order.save(
            update_fields=[
                "status",
                "admin_confirmed",
                "admin_confirmed_at",
                "admin_confirmed_by"
            ]
        )

        shipment, created = Shipment.objects.get_or_create(
            order=order
        )

        shipment.shiprocket_order_id = str(
            response.get("order_id", "")
        )

        shipment.shipment_id = str(
            response.get("shipment_id", "")
        )

        shipment.awb_code = response.get("awb_code") or ""

        shipment.courier_company = (
            response.get("courier_name") or ""
        )

        shipment.status = response.get("status") or "NEW"

        # Do not overwrite shipment.shipping_charge here.
        # Keep the customer-facing order shipping charge unchanged.

        shipment.save()

        print("Shipment Saved Successfully")
        print("Shipment ID:", shipment.id)

    except Exception as e:
        return Response(
            {
                "success": False,
                "message": (
                    "Shiprocket order was created, but local "
                    "shipment details could not be saved."
                ),
                "error": str(e),
                "shiprocket_response": response
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    return Response(
        {
            "success": True,
            "message": "Shiprocket order created successfully.",
            "shiprocket_response": response
        },
        status=status.HTTP_201_CREATED
    )



class ShipmentListAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminOrSupport]

    def post(self, request):
        try:
            shipments = Shipment.objects.select_related(
                "order"
            ).order_by("-created_at")

            serializer = ShipmentListSerializer(
                shipments,
                many=True
            )

            return Response({
                "success": True,
                "message": "Shipment list fetched successfully.",
                "count": shipments.count(),
                "data": serializer.data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({
                "success": False,
                "message": "Failed to fetch shipment list.",
                "error": str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
                    
# class AssignAWBAPIView(APIView):

#     authentication_classes = [JWTAuthentication]
#     permission_classes = [IsAuthenticated]

#     def post(self, request):

#         shipment_id = request.data.get("shipment_id")
#         courier_id = request.data.get("courier_id")

#         # --------------------------------
#         # Validate Shipment ID
#         # --------------------------------
#         if not shipment_id:
#             return Response(
#                 {
#                     "success": False,
#                     "message": "shipment_id is required."
#                 },
#                 status=status.HTTP_400_BAD_REQUEST
#             )

#         # --------------------------------
#         # Validate Courier ID
#         # --------------------------------
#         if not courier_id:
#             return Response(
#                 {
#                     "success": False,
#                     "message": "courier_id is required."
#                 },
#                 status=status.HTTP_400_BAD_REQUEST
#             )

#         # --------------------------------
#         # Find Shipment
#         # --------------------------------
#         try:

#             shipment = Shipment.objects.get(
#                 shipment_id=str(shipment_id)
#             )

#         except Shipment.DoesNotExist:

#             return Response(
#                 {
#                     "success": False,
#                     "message": "Shipment not found."
#                 },
#                 status=status.HTTP_404_NOT_FOUND
#             )

#         # --------------------------------
#         # Assign AWB
#         # --------------------------------
#         try:

#             response = ShiprocketService.assign_awb(
#                 shipment_id=shipment_id,
#                 courier_company_id=courier_id
#             )

#             print("========================================")
#             print("        SHIPROCKET ASSIGN AWB")
#             print("========================================")
#             print("Shipment ID :", shipment_id)
#             print("Courier ID  :", courier_id)
#             print("Response    :", response)
#             print("========================================")

#             # --------------------------------
#             # Check AWB Assignment Status
#             # --------------------------------
#             if response.get("awb_assign_status") == 1:

#                 data = response.get(
#                     "response",
#                     {}
#                 )

#                 # Shiprocket response:
#                 #
#                 # response:
#                 # {
#                 #     "data": {
#                 #         ...
#                 #     }
#                 # }
#                 #
#                 if isinstance(data, dict) and "data" in data:
#                     data = data["data"]

#                 # --------------------------------
#                 # Extract AWB Data
#                 # --------------------------------

#                 awb_code = data.get(
#                     "awb_code"
#                 )

#                 assigned_courier_id = data.get(
#                     "courier_company_id"
#                 )

#                 courier_name = data.get(
#                     "courier_name"
#                 )

#                 freight_charges = data.get(
#                     "freight_charges"
#                 )

#                 # --------------------------------
#                 # Update Shipment
#                 # --------------------------------

#                 shipment.awb_code = awb_code

#                 shipment.courier_company = courier_name

#                 shipment.status = "AWB_ASSIGNED"

#                 if freight_charges is not None:
#                     shipment.shipping_charge = freight_charges

#                 shipment.save(
#                     update_fields=[
#                         "awb_code",
#                         "courier_company",
#                         "shipping_charge",
#                         "status",
#                         "updated_at"
#                     ]
#                 )

#                 # --------------------------------
#                 # Success Response
#                 # --------------------------------

#                 return Response(
#                     {
#                         "success": True,
#                         "message": "AWB assigned successfully.",

#                         "requested": {
#                             "shipment_id": shipment_id,
#                             "courier_id": courier_id
#                         },

#                         "assigned": {
#                             "courier_company_id": assigned_courier_id,
#                             "courier_name": courier_name,
#                             "awb_code": awb_code,
#                             "freight_charges": freight_charges
#                         },

#                         "data": response
#                     },
#                     status=status.HTTP_200_OK
#                 )

#             # --------------------------------
#             # AWB Assignment Failed
#             # --------------------------------

#             return Response(
#                 {
#                     "success": False,
#                     "message": "AWB assignment failed.",

#                     "requested": {
#                         "shipment_id": shipment_id,
#                         "courier_id": courier_id
#                     },

#                     "data": response
#                 },
#                 status=status.HTTP_400_BAD_REQUEST
#             )

#         except Exception as e:

#             print("========== Assign AWB Exception ==========")
#             print(str(e))

#             return Response(
#                 {
#                     "success": False,
#                     "message": "Something went wrong while assigning AWB.",
#                     "error": str(e)
#                 },
#                 status=status.HTTP_500_INTERNAL_SERVER_ERROR
#             )
class AssignAWBAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # The shipment row stays locked while Shiprocket is called, so a
        # double click cannot assign an AWB twice.
        with transaction.atomic():
            return self._assign_locked(request)

    def _assign_locked(self, request):

        role_name = getattr(getattr(request.user, "role", None), "role_name", "")
        if not (request.user.is_staff or request.user.is_superuser or str(role_name).lower() == "admin"):
            return Response({"success": False, "message": "Admin access required."}, status=status.HTTP_403_FORBIDDEN)

        shipment_id = request.data.get("shipment_id")

        # --------------------------------
        # Validate Shipment ID
        # --------------------------------
        if not shipment_id:

            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # --------------------------------
        # Find Shipment
        # --------------------------------
        try:

            shipment = Shipment.objects.select_for_update().get(
                shipment_id=str(shipment_id)
            )

        except Shipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Shipment not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # --------------------------------
        # Get Order
        # --------------------------------
        order = shipment.order

        if not order.admin_confirmed:
            return Response({"success": False, "message": "Order must be admin-confirmed before AWB assignment."}, status=status.HTTP_409_CONFLICT)

        # Idempotent: an AWB that is already assigned is never re-requested.
        if shipment.awb_code:
            return Response(
                {
                    "success": True,
                    "message": "AWB is already assigned for this shipment.",
                    "already_assigned": True,
                    "requested": {"shipment_id": shipment_id},
                    "awb_code": shipment.awb_code,
                    "order": {
                        "order_id": order.id,
                        "order_number": order.order_number,
                        "courier_id": order.courier_id,
                        "courier_name": order.courier_name,
                    },
                },
                status=status.HTTP_200_OK
            )

        if not order:

            return Response(
                {
                    "success": False,
                    "message": "Order not found for this shipment."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # --------------------------------
        # Get Courier ID From Order
        # --------------------------------

        courier_id = order.courier_id

        if not courier_id:

            return Response(
                {
                    "success": False,
                    "message": "Courier ID not found in order."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        print("========================================")
        print("        ASSIGN AWB")
        print("========================================")
        print("Shipment ID :", shipment_id)
        print("Order ID    :", order.id)
        print("Order No    :", order.order_number)
        print("Courier ID  :", courier_id)
        print("Courier     :", order.courier_name)
        print("========================================")

        # --------------------------------
        # Assign AWB
        # --------------------------------
        try:

            response = ShiprocketService.assign_awb(

                shipment_id=shipment_id,

                courier_company_id=courier_id
            )

            # A rate quote can become stale before AWB assignment. If the
            # selected courier is rejected, refresh serviceability for this
            # exact seller pickup and try the other currently returned options
            # on the same Shiprocket shipment.
            fallback_attempts = []
            if str(response.get("awb_assign_status")) != "1":
                try:
                    item_rows = list(order.itemss.select_related("product"))
                    if item_rows:
                        package = calculate_package_dimensions(
                            (row.product, row.quantity) for row in item_rows
                        )
                        refreshed = ShiprocketService.check_serviceability(
                            pickup_pincode=order.company.pincode,
                            delivery_pincode=order.address.pincode,
                            weight=package["weight"], length=package["length"],
                            breadth=package["breadth"], height=package["height"],
                            cod=(order.payment_method == "COD"),
                        )
                        couriers = (refreshed.get("data") or {}).get("available_courier_companies") or []
                        # Only surface couriers, never dearer than what the buyer
                        # paid (plus an optional allowance), cheapest first.
                        cod = order.payment_method == "COD"
                        paid_charge = Decimal(str(order.shipping_charge or 0))
                        allowed_charge = paid_charge + Decimal(str(
                            getattr(settings, "SHIPROCKET_AWB_FALLBACK_MAX_EXTRA_CHARGE", 0)
                        ))
                        candidates = []
                        for option in couriers:
                            candidate_id = option.get("courier_company_id")
                            if not candidate_id or str(candidate_id) == str(courier_id):
                                continue
                            skipped = None
                            charge = None
                            if option.get("is_surface") is not True:
                                skipped = "not a surface courier"
                            else:
                                charge = calculate_courier_charge(option, cod=cod)
                                if charge > allowed_charge:
                                    skipped = (
                                        f"charge {charge} is above the allowed "
                                        f"shipping charge {allowed_charge}"
                                    )
                            if skipped:
                                fallback_attempts.append({
                                    "courier_id": candidate_id,
                                    "courier_name": option.get("courier_name"),
                                    "skipped": skipped,
                                })
                                continue
                            candidates.append((charge, option))
                        candidates.sort(key=lambda row: row[0])
                        for _charge, option in candidates:
                            candidate_id = option.get("courier_company_id")
                            candidate_response = ShiprocketService.assign_awb(
                                shipment_id=shipment_id,
                                courier_company_id=candidate_id,
                            )
                            fallback_attempts.append({
                                "courier_id": candidate_id,
                                "courier_name": option.get("courier_name"),
                                "response": candidate_response,
                            })
                            if str(candidate_response.get("awb_assign_status")) == "1":
                                response = candidate_response
                                courier_id = candidate_id
                                order.courier_id = candidate_id
                                order.courier_name = option.get("courier_name") or order.courier_name
                                break
                except Exception as fallback_error:
                    fallback_attempts.append({"error": str(fallback_error)})

            print("========================================")
            print("        SHIPROCKET ASSIGN AWB")
            print("========================================")
            print("Shipment ID :", shipment_id)
            print("Courier ID  :", courier_id)
            print("Response    :", response)
            print("========================================")

            # --------------------------------
            # Check AWB Assignment Status
            # --------------------------------

            if str(response.get("awb_assign_status")) == "1":

                data = response.get(
                    "response",
                    {}
                )

                # --------------------------------
                # Handle Nested Data
                # --------------------------------

                if (
                    isinstance(data, dict)
                    and
                    "data" in data
                ):

                    data = data["data"]

                # --------------------------------
                # Extract AWB Data
                # --------------------------------

                awb_code = data.get(
                    "awb_code"
                )

                assigned_courier_id = data.get(
                    "courier_company_id"
                )

                courier_name = data.get(
                    "courier_name"
                )

                freight_charges = data.get(
                    "freight_charges"
                )

                # --------------------------------
                # Update Shipment
                # --------------------------------

                shipment.awb_code = awb_code

                shipment.courier_company = (
                    courier_name
                )

                shipment.status = (
                    "AWB_ASSIGNED"
                )

                if freight_charges is not None:

                    shipment.shipping_charge = (
                        freight_charges
                    )

                shipment.save(
                    update_fields=[
                        "awb_code",
                        "courier_company",
                        "shipping_charge",
                        "status",
                        "updated_at"
                    ]
                )

                # --------------------------------
                # Also Update Order Courier
                # --------------------------------

                if assigned_courier_id:

                    order.courier_id = (
                        assigned_courier_id
                    )

                if courier_name:

                    order.courier_name = (
                        courier_name
                    )

                if freight_charges is not None:

                    order.shipping_charge = (
                        freight_charges
                    )

                order.save(
                    update_fields=[
                        "courier_id",
                        "courier_name",
                        "shipping_charge",
                        "updated_at"
                    ]
                )

                # --------------------------------
                # Success Response
                # --------------------------------

                return Response(
                    {
                        "success": True,

                        "message": (
                            "AWB assigned successfully."
                        ),

                        "requested": {
                            "shipment_id": shipment_id
                        },

                        "order": {

                            "order_id": order.id,

                            "order_number": (
                                order.order_number
                            ),

                            "courier_id": (
                                order.courier_id
                            ),

                            "courier_name": (
                                order.courier_name
                            )
                        },

                        "assigned": {

                            "courier_company_id": (
                                assigned_courier_id
                            ),

                            "courier_name": (
                                courier_name
                            ),

                            "awb_code": (
                                awb_code
                            ),

                            "freight_charges": (
                                freight_charges
                            )
                        },

                        "data": response
                    },

                    status=status.HTTP_200_OK
                )

            # --------------------------------
            # AWB Assignment Failed
            # --------------------------------

            return Response(
                {
                    "success": False,

                    "message": (
                        "AWB assignment failed."
                    ),

                    "shipment_id": shipment_id,

                    "order_id": order.id,

                    "order_number": (
                        order.order_number
                    ),

                    "courier_id": courier_id,

                    "courier_name": (
                        order.courier_name
                    ),

                    "data": response,
                    "fallback_attempts": fallback_attempts,
                },

                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:

            print(
                "========== Assign AWB Exception =========="
            )

            print(
                str(e)
            )

            return Response(
                {
                    "success": False,

                    "message": (
                        "Something went wrong while assigning AWB."
                    ),

                    "error": str(e)
                },

                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
class GenerateLabelAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            shipment = Shipment.objects.get(
                shipment_id=str(shipment_id)
            )

        except Shipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Shipment not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        try:

            response = ShiprocketService.generate_label(shipment_id)

            print(response)

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # Save label URL if available
        if response.get("label_created") == 1:

            shipment.label_url = (
                response.get("label_url")
                or response.get("label_download")
                or ""
            )

            shipment.save()

        return Response(
            {
                "success": True,
                "shiprocket_response": response
            }
        )    
        
        
class PickupRequestAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            shipment = Shipment.objects.get(
                shipment_id=str(shipment_id)
            )

        except Shipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Shipment not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        try:

            response = ShiprocketService.request_pickup(shipment_id)

            print(response)

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        if response.get("pickup_status") == 1:

            shipment.pickup_request_id = str(
                response.get("request_id", "")
            )

            shipment.pickup_status = "REQUESTED"

            shipment.save()

        return Response(
            {
                "success": True,
                "shiprocket_response": response
            }
        )        
        
        
class TrackShipmentAPIView(APIView):
    # Buyer, seller company owner or admin (checked in post).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            shipment = Shipment.objects.get(
                shipment_id=str(shipment_id)
            )

        except Shipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Shipment not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        tracked_order = shipment.order
        role_name = getattr(getattr(request.user, "role", None), "role_name", "")
        if not (
            request.user.is_staff
            or request.user.is_superuser
            or str(role_name).lower() == "admin"
            or tracked_order.user_id == request.user.id
            or (
                tracked_order.company.user_id is not None
                and tracked_order.company.user_id == request.user.id
            )
        ):
            return Response(
                {
                    "success": False,
                    "message": "You are not allowed to track this shipment."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        try:

            response = ShiprocketService.track_shipment(
                shipment.shipment_id
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # Save tracking response
        shipment.tracking_data = response

        tracking_data = response.get("tracking_data", {})
        shipment_track = tracking_data.get("shipment_track", [])

        if shipment_track:

            latest = shipment_track[0]

            shipment.status = latest.get(
                "current_status",
                shipment.status
            )

            if latest.get("awb_code"):
                shipment.awb_code = latest.get("awb_code")

            if latest.get("courier_name"):
                shipment.courier_company = latest.get("courier_name")

        shipment.save()

        return Response(
            {
                "success": True,
                "message": "Shipment tracked successfully.",
                "data": response
            }
        )  
        
class GenerateManifestAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            shipment = Shipment.objects.get(
                shipment_id=str(shipment_id)
            )

        except Shipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Shipment not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        try:

            response = ShiprocketService.generate_manifest(
                shipment.shipment_id
            )

            print(response)

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        if response.get("manifest_url"):

            shipment.manifest_url = response.get("manifest_url")
            shipment.save()

        return Response(
            {
                "success": True,
                "message": "Manifest generated successfully.",
                "data": response
            }
        ) 
        
        


class CancelOrderAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        order_id = request.data.get("order_id")
        upi_id = request.data.get("upi_id", "").strip()

        # 1. Order ID validation
        if not order_id:
            return Response(
                {
                    "success": False,
                    "message": "order_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # 2. Order fetch करा
        try:
            order = ShipOrder.objects.get(id=order_id)
        except ShipOrder.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": "Order not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # 2a. Only the buyer, the seller company's owner, or an admin
        #     may cancel this order.
        role_name = getattr(getattr(request.user, "role", None), "role_name", "")
        is_admin = (
            request.user.is_staff
            or request.user.is_superuser
            or str(role_name).lower() == "admin"
        )
        is_buyer = order.user_id == request.user.id
        is_company_owner = (
            order.company.user_id is not None
            and order.company.user_id == request.user.id
        )

        if not (is_admin or is_buyer or is_company_owner):
            return Response(
                {
                    "success": False,
                    "message": "You are not allowed to cancel this order."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # 3. आधीच delivered किंवा cancelled असल्यास cancel करू नका
        blocked_statuses = [
            "CANCELLED",
            "DELIVERED",
            "RETURNED",
            "REFUNDED",
            "COMPLETED",
        ]

        if str(order.status).upper() in blocked_statuses:
            return Response(
                {
                    "success": False,
                    "message": (
                        f"Order cannot be cancelled because "
                        f"its current status is {order.status}."
                    ),
                    "order_status": order.status,
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # 4. PREPAID असल्यास UPI ID आवश्यक
        payment_method = str(order.payment_method).upper()

        if payment_method == "PREPAID":

            if not upi_id:
                return Response(
                    {
                        "success": False,
                        "message": "upi_id is required for PREPAID order cancellation."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            upi_pattern = (
                r"^[a-zA-Z0-9._-]{2,256}"
                r"@[a-zA-Z0-9.-]{2,64}$"
            )

            if not re.match(upi_pattern, upi_id):
                return Response(
                    {
                        "success": False,
                        "message": "Invalid UPI ID format."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        # 5. Shipment आहे का ते तपासा
        shipment = Shipment.objects.filter(
            order_id=order.id
        ).first()

        shiprocket_response = None
        shiprocket_cancelled = False

        # 6. Shipment आणि Shiprocket Order ID दोन्ही असल्यासच
        #    Shiprocket cancellation करा.
        #    Shipment नसेल तर local order cancellation सुरू राहील.
        if shipment and shipment.shiprocket_order_id:

            try:
                shiprocket_response = (
                    ShiprocketService.cancel_order(
                        shipment.shiprocket_order_id
                    )
                )

                if not isinstance(shiprocket_response, dict):
                    return Response(
                        {
                            "success": False,
                            "message": (
                                "Invalid response received from Shiprocket. "
                                "Local order was not cancelled."
                            )
                        },
                        status=status.HTTP_502_BAD_GATEWAY
                    )

                response_message = str(
                    shiprocket_response.get("message", "")
                ).lower()

                if (
                    shiprocket_response.get("success") is False
                    or any(
                        word in response_message
                        for word in ["cannot", "failed", "error"]
                    )
                ):
                    return Response(
                        {
                            "success": False,
                            "message": (
                                "Shiprocket cancellation failed. "
                                "Local order was not cancelled."
                            ),
                            "shiprocket_response": shiprocket_response,
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                shiprocket_cancelled = True

            except requests.exceptions.HTTPError as e:
                return Response(
                    {
                        "success": False,
                        "message": "Shiprocket API returned an HTTP error.",
                        "error": str(e),
                    },
                    status=status.HTTP_502_BAD_GATEWAY
                )

            except requests.exceptions.RequestException as e:
                return Response(
                    {
                        "success": False,
                        "message": "Unable to connect to Shiprocket.",
                        "error": str(e),
                    },
                    status=status.HTTP_502_BAD_GATEWAY
                )

            except Exception as e:
                return Response(
                    {
                        "success": False,
                        "message": "Shiprocket cancellation failed.",
                        "error": str(e),
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

        # 7. Shipment नसला तरी local order cancel करा
        try:
            with transaction.atomic():

                order.status = "CANCELLED"

                update_fields = ["status"]

                if payment_method == "PREPAID":
                    # तुमच्या model मधील field नाव UPI_ID असल्यास
                    order.UPI_ID = upi_id
                    update_fields.append("UPI_ID")

                if hasattr(order, "updated_at"):
                    update_fields.append("updated_at")

                order.save(update_fields=update_fields)
                release_reserved_stock(order)

                # Shipment उपलब्ध असल्यास त्याचा status update करा
                if shipment:
                    shipment.status = "ORDER_CANCELLED"
                    shipment.pickup_status = "CANCELLED"

                    shipment_update_fields = [
                        "status",
                        "pickup_status",
                    ]

                    if hasattr(shipment, "updated_at"):
                        shipment_update_fields.append("updated_at")

                    shipment.save(
                        update_fields=shipment_update_fields
                    )

        except Exception as e:
            return Response(
                {
                    "success": False,
                    "message": "Failed to cancel local order.",
                    "error": str(e),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # 8. Success response
        return Response(
            {
                "success": True,
                "message": (
                    "Order cancelled successfully."
                    if shipment
                    else "Order cancelled successfully. Shipment was not found."
                ),
                "data": {
                    "order_id": order.id,
                    "order_number": order.order_number,
                    "payment_method": order.payment_method,
                    "order_status": order.status,
                    "upi_id": (
                        upi_id
                        if payment_method == "PREPAID"
                        else None
                    ),
                    "shipment_found": bool(shipment),
                    "shipment_status": (
                        shipment.status if shipment else None
                    ),
                    "shiprocket_cancelled": shiprocket_cancelled,
                    "shiprocket_response": shiprocket_response,
                    "refund_amount": (
                        str(order.total_amount)
                        if payment_method == "PREPAID"
                        else "0.00"
                    ),
                    "refund_status": (
                        "REFUND_REQUIRED"
                        if payment_method == "PREPAID"
                        else "NOT_APPLICABLE"
                    ),
                },
            },
            status=status.HTTP_200_OK
        )        
        
        


class CompanyCancelledPrepaidOrderListAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user

            # Request मधून company_id घ्या
            company_id = request.data.get("company_id")

            if not company_id:
                return Response({
                    "success": False,
                    "message": "company_id is required."
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                company_id = int(company_id)

                if company_id <= 0:
                    raise ValueError

            except (ValueError, TypeError):
                return Response({
                    "success": False,
                    "message": "Valid company_id is required."
                }, status=status.HTTP_400_BAD_REQUEST)

            # कंपनी login केलेल्या user चीच आहे का ते तपासा
            company = Company.objects.filter(
                id=company_id,
                user=user
            ).first()

            if not company:
                return Response({
                    "success": False,
                    "message": "Company not found or you do not have access to this company."
                }, status=status.HTTP_403_FORBIDDEN)

            # फक्त या कंपनीचे Cancelled Prepaid Orders
            orders = (
                ShipOrder.objects.filter(
                    company_id=company.id,
                    payment_method="PREPAID",
                    status="CANCELLED"
                )
                .select_related(
                    "company",
                    "product",
                    "user",
                    "address"
                )
                .order_by("-id")
            )

            data = []

            for order in orders:
                data.append({
                    "order_id": order.id,
                    "order_number": order.order_number,

                    "company_id": order.company_id,
                    "company_name": order.company.name,

                    "product_id": order.product_id,
                    "product_name": (
                        order.product.name
                        if order.product else None
                    ),

                    "customer_id": order.user_id,
                    "quantity": order.quantity,

                    "payment_method": order.payment_method,
                    "order_status": order.status,

                    "created_at": getattr(
                        order, "created_at", None
                    ),
                    "updated_at": getattr(
                        order, "updated_at", None
                    ),
                })

            return Response({
                "success": True,
                "message": "Cancelled prepaid orders fetched successfully.",
                "company_id": company.id,
                "company_name": company.name,
                "count": len(data),
                "data": data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({
                "success": False,
                "message": "Failed to fetch cancelled prepaid orders.",
                "error": str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .models import ShipOrder


class PrepaidCancelledOrderListAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        try:
            orders = (
                ShipOrder.objects
                .filter(
                    payment_method="PREPAID",
                    status="CANCELLED"
                )
                .select_related(
                    "user",
                    "company",
                    "product",
                    "address"
                )
                .order_by("-id")
            )

            data = []

            for order in orders:
                data.append({
                    "order_id": order.id,
                    "order_number": order.order_number,

                    "user_id": order.user_id,
                    "company_id": order.company_id,

                    "product_id": order.product_id,
                    "product": (
                        order.product.name
                        if order.product
                        else None
                    ),

                    "quantity": order.quantity,

                    "payment_method": order.payment_method,
                    "payment_status": order.payment_status,

                    # Cancellation refund UPI ID
                    "upi_id": order.UPI_ID,

                    # Amount information
                    "subtotal": str(order.subtotal),
                    "shipping_charge": str(order.shipping_charge),
                    "tax_amount": str(order.tax_amount),
                    "discount_amount": str(order.discount_amount),
                    "refund_amount": str(order.total_amount),
                    "currency": "INR",

                    "status": order.status,
                    "source": order.source,
                    "notes": order.notes,

                    "created_at": order.created_at,
                    "updated_at": order.updated_at,
                })

            return Response(
                {
                    "success": True,
                    "message": (
                        "Prepaid cancelled orders fetched successfully."
                    ),
                    "count": len(data),
                    "data": data
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                {
                    "success": False,
                    "message": "Failed to fetch prepaid cancelled orders.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
     
        
class CancelPickupAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            shipment = Shipment.objects.get(
                shipment_id=shipment_id
            )

        except Shipment.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": "Shipment not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # AWB validation
        if not shipment.awb_code:
            return Response(
                {
                    "success": False,
                    "message": "AWB not found for this shipment."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Already cancelled locally
        if shipment.status == "ORDER_CANCELLED":
            return Response(
                {
                    "success": False,
                    "message": "Order is already cancelled.",
                    "shipment_id": shipment.shipment_id,
                    "awb_code": shipment.awb_code
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            response = ShiprocketService.cancel_shipment_by_awb(
                shipment.awb_code
            )

        except requests.exceptions.HTTPError as e:

            return Response(
                {
                    "success": False,
                    "message": "Shiprocket cancellation failed.",
                    "error": str(e),
                    "shiprocket_response": (
                        e.response.json()
                        if e.response is not None
                        else None
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        except requests.exceptions.RequestException as e:

            return Response(
                {
                    "success": False,
                    "message": "Unable to connect with Shiprocket.",
                    "error": str(e)
                },
                status=status.HTTP_502_BAD_GATEWAY
            )

        # Shiprocket business-level failure
        message = str(
            response.get("message", "")
        ).lower()

        if "cannot be cancelled" in message:

            return Response(
                {
                    "success": False,
                    "message": response.get(
                        "message",
                        "AWB cannot be cancelled."
                    ),
                    "shipment_id": shipment.shipment_id,
                    "awb_code": shipment.awb_code,
                    "data": response
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Only after successful Shiprocket cancellation
        shipment.pickup_status = "CANCELLED"
        shipment.status = "ORDER_CANCELLED"

        shipment.save(
            update_fields=[
                "pickup_status",
                "status"
            ]
        )

        return Response(
            {
                "success": True,
                "message": "Shipment cancelled successfully.",
                "shipment_id": shipment.shipment_id,
                "awb_code": shipment.awb_code,
                "data": response
            },
            status=status.HTTP_200_OK
        )    
                 
                 
                 
class DownloadLabelAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": "shipment_id is required"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            response = ShiprocketService.download_label(
                shipment_id
            )

            return Response(
                {
                    "success": True,
                    "message": "Label generated successfully.",
                    "data": response
                },
                status=status.HTTP_200_OK
            )

        except requests.exceptions.HTTPError as e:

            return Response(
                {
                    "success": False,
                    "message": "Shiprocket label API failed.",
                    "error": str(e),

                    "shipment_id": shipment_id
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Something went wrong while downloading label.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
            
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.permissions import IsAuthenticated
import requests


class DownloadMultipleLabelsMultipleAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        shipment_ids = request.data.get("shipment_ids")

        # --------------------------------------------------
        # VALIDATION
        # --------------------------------------------------
        if not shipment_ids:
            return Response(
                {
                    "success": False,
                    "message": "shipment_ids is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not isinstance(shipment_ids, list):
            return Response(
                {
                    "success": False,
                    "message": "shipment_ids must be a list."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if len(shipment_ids) == 0:
            return Response(
                {
                    "success": False,
                    "message": "At least one shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # --------------------------------------------------
        # REMOVE DUPLICATE IDS
        # --------------------------------------------------
        shipment_ids = list(dict.fromkeys(shipment_ids))

        results = []

        success_count = 0
        failed_count = 0

        # --------------------------------------------------
        # DOWNLOAD / GENERATE LABEL FOR EACH SHIPMENT
        # --------------------------------------------------
        for shipment_id in shipment_ids:

            try:

                response = ShiprocketService.download_label(
                    shipment_id
                )

                results.append(
                    {
                        "shipment_id": shipment_id,
                        "success": True,
                        "message": "Label generated successfully.",
                        "data": response
                    }
                )

                success_count += 1

            except requests.exceptions.HTTPError as e:

                failed_count += 1

                error_message = str(e)

                # Try to get Shiprocket response
                try:
                    if e.response is not None:
                        error_message = e.response.text
                except Exception:
                    pass

                results.append(
                    {
                        "shipment_id": shipment_id,
                        "success": False,
                        "message": "Shiprocket label API failed.",
                        "error": error_message
                    }
                )

            except Exception as e:

                failed_count += 1

                results.append(
                    {
                        "shipment_id": shipment_id,
                        "success": False,
                        "message": "Something went wrong while downloading label.",
                        "error": str(e)
                    }
                )

        # --------------------------------------------------
        # FINAL RESPONSE
        # --------------------------------------------------

        if success_count == len(shipment_ids):

            return Response(
                {
                    "success": True,
                    "message": "All labels generated successfully.",
                    "total_shipments": len(shipment_ids),
                    "success_count": success_count,
                    "failed_count": failed_count,
                    "data": results
                },
                status=status.HTTP_200_OK
            )

        elif success_count > 0:

            return Response(
                {
                    "success": True,
                    "message": "Some labels generated successfully and some failed.",
                    "total_shipments": len(shipment_ids),
                    "success_count": success_count,
                    "failed_count": failed_count,
                    "data": results
                },
                status=status.HTTP_207_MULTI_STATUS
            )

        else:

            return Response(
                {
                    "success": False,
                    "message": "Failed to generate all labels.",
                    "total_shipments": len(shipment_ids),
                    "success_count": success_count,
                    "failed_count": failed_count,
                    "data": results
                },
                status=status.HTTP_400_BAD_REQUEST
            )   
            
import requests
from io import BytesIO

from django.http import HttpResponse

from rest_framework.views import APIView
from rest_framework import status
from rest_framework.response import Response

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.permissions import IsAuthenticated

from pypdf import PdfReader, PdfWriter


class DownloadMultipleLabelsPDFAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        shipment_ids = request.data.get("shipment_ids")

        # -----------------------------------------
        # VALIDATION
        # -----------------------------------------

        if not shipment_ids:

            return Response(
                {
                    "success": False,
                    "message": "shipment_ids is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not isinstance(shipment_ids, list):

            return Response(
                {
                    "success": False,
                    "message": "shipment_ids must be a list."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if len(shipment_ids) == 0:

            return Response(
                {
                    "success": False,
                    "message": "At least one shipment_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Remove duplicate shipment IDs
        shipment_ids = list(dict.fromkeys(shipment_ids))

        writer = PdfWriter()

        failed_shipments = []
        success_shipments = []

        # -----------------------------------------
        # PROCESS EACH SHIPMENT
        # -----------------------------------------

        for shipment_id in shipment_ids:

            try:

                # -----------------------------------------
                # CALL SHIPROCKET LABEL API
                # -----------------------------------------

                label_response = ShiprocketService.download_label(
                    shipment_id
                )

                print(
                    f"Label response for {shipment_id}:",
                    label_response
                )

                # -----------------------------------------
                # GET LABEL URL
                # -----------------------------------------

                label_url = None

                if isinstance(label_response, dict):

                    label_url = (
                        label_response.get("label_url")
                        or label_response.get("url")
                        or label_response.get("label")
                    )

                # Sometimes response can be nested
                if not label_url and isinstance(label_response, dict):

                    data = label_response.get("data")

                    if isinstance(data, dict):

                        label_url = (
                            data.get("label_url")
                            or data.get("url")
                            or data.get("label")
                        )

                if not label_url:

                    failed_shipments.append(
                        {
                            "shipment_id": shipment_id,
                            "error": "Label URL not found."
                        }
                    )

                    continue

                # -----------------------------------------
                # DOWNLOAD LABEL PDF
                # -----------------------------------------

                pdf_response = requests.get(
                    label_url,
                    timeout=60
                )

                pdf_response.raise_for_status()

                # -----------------------------------------
                # READ PDF
                # -----------------------------------------

                pdf_file = BytesIO(pdf_response.content)

                reader = PdfReader(pdf_file)

                # -----------------------------------------
                # ADD ALL PAGES
                # -----------------------------------------

                for page in reader.pages:

                    writer.add_page(page)

                success_shipments.append(shipment_id)

            except requests.exceptions.RequestException as e:

                failed_shipments.append(
                    {
                        "shipment_id": shipment_id,
                        "error": f"PDF download failed: {str(e)}"
                    }
                )

            except Exception as e:

                failed_shipments.append(
                    {
                        "shipment_id": shipment_id,
                        "error": str(e)
                    }
                )

        # -----------------------------------------
        # NO PDF GENERATED
        # -----------------------------------------

        if not success_shipments:

            return Response(
                {
                    "success": False,
                    "message": "No labels could be generated.",
                    "total_shipments": len(shipment_ids),
                    "success_count": 0,
                    "failed_count": len(failed_shipments),
                    "failed_shipments": failed_shipments
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # -----------------------------------------
        # CREATE FINAL PDF
        # -----------------------------------------

        output = BytesIO()

        writer.write(output)

        output.seek(0)

        # -----------------------------------------
        # RESPONSE
        # -----------------------------------------

        response = HttpResponse(
            output.getvalue(),
            content_type="application/pdf"
        )

        response["Content-Disposition"] = (
            'attachment; filename="multiple_labels.pdf"'
        )

        # Optional custom headers
        response["X-Total-Shipments"] = str(
            len(shipment_ids)
        )

        response["X-Success-Count"] = str(
            len(success_shipments)
        )

        response["X-Failed-Count"] = str(
            len(failed_shipments)
        )

        return response                     



class DownloadInvoiceAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        try:

            # --------------------------------
            # Get Order ID
            # --------------------------------

            order_id = request.data.get("order_id")

            print("===================================")
            print("DOWNLOAD INVOICE API")
            print("REQUEST USER:", request.user)
            print("REQUEST USER ID:", request.user.id)
            print("ORDER ID:", order_id)
            print("===================================")

            if not order_id:

                return Response(
                    {
                        "success": False,
                        "message": "order_id is required."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # --------------------------------
            # Get Order
            # --------------------------------

            try:

                order = (
                    ShipOrder.objects
                    .select_related(
                        "shipment",
                        "company",
                        "company__user",
                        "product",
                        "user"
                    )
                    .get(id=order_id)
                )

            except ShipOrder.DoesNotExist:

                return Response(
                    {
                        "success": False,
                        "message": "Order not found."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            print("-----------------------------------")
            print("ORDER ID:", order.id)
            print("ORDER NUMBER:", order.order_number)
            print("CUSTOMER USER ID:", order.user_id)
            print("COMPANY ID:", order.company_id)
            print("COMPANY USER ID:", order.company.user_id)
            print("-----------------------------------")

            # --------------------------------
            # Authorization
            # --------------------------------

            is_customer = (
                order.user_id == request.user.id
            )

            is_company_user = (
                order.company.user_id == request.user.id
            )

            print("IS CUSTOMER:", is_customer)
            print("IS COMPANY USER:", is_company_user)

            if not is_customer and not is_company_user:

                return Response(
                    {
                        "success": False,
                        "message": "You are not authorized to download this invoice."
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            # --------------------------------
            # Get Shipment
            # --------------------------------

            try:

                shipment = order.shipment

            except Shipment.DoesNotExist:

                return Response(
                    {
                        "success": False,
                        "message": "Shipment not found for this order."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            print("-----------------------------------")
            print("SHIPMENT ID:", shipment.id)
            print(
                "SHIPROCKET ORDER ID:",
                shipment.shiprocket_order_id
            )
            print("-----------------------------------")

            # --------------------------------
            # Validate Shiprocket Order ID
            # --------------------------------

            if not shipment.shiprocket_order_id:

                return Response(
                    {
                        "success": False,
                        "message": "Shiprocket order ID not found."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # --------------------------------
            # Download Invoice
            # --------------------------------

            try:

                response = ShiprocketService.download_invoice(
                    shipment.shiprocket_order_id
                )

                print("===================================")
                print("SHIPROCKET INVOICE RESPONSE")
                print(response)
                print("===================================")

            except requests.exceptions.HTTPError as e:

                print("SHIPROCKET HTTP ERROR:", str(e))

                return Response(
                    {
                        "success": False,
                        "message": "Shiprocket invoice request failed.",
                        "shiprocket_response": (
                            e.response.text
                            if e.response is not None
                            else None
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            except requests.exceptions.RequestException as e:

                print("SHIPROCKET REQUEST ERROR:", str(e))

                return Response(
                    {
                        "success": False,
                        "message": "Unable to connect to Shiprocket.",
                        "error": str(e)
                    },
                    status=status.HTTP_502_BAD_GATEWAY
                )

            # --------------------------------
            # Success
            # --------------------------------

            return Response(
                {
                    "success": True,
                    "message": "Invoice downloaded successfully.",
                    "order_id": order.id,
                    "order_number": order.order_number,
                    "shiprocket_order_id": shipment.shiprocket_order_id,
                    "user_type": (
                        "company_user"
                        if is_company_user
                        else "customer"
                    ),
                    "data": response
                },
                status=status.HTTP_200_OK
            )

        # --------------------------------
        # Catch Any Unexpected Error
        # --------------------------------

        except Exception as e:

            import traceback

            print("===================================")
            print("DOWNLOAD INVOICE ERROR")
            print("ERROR:", str(e))
            print("TRACEBACK:")
            traceback.print_exc()
            print("===================================")

            return Response(
                {
                    "success": False,
                    "message": "Internal server error.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class DownloadManifestAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        shipment_id = request.data.get("shipment_id")

        if not shipment_id:
            return Response(
                {"success": False, "message": "shipment_id is required"},
                status=400
            )

        response = ShiprocketService.download_manifest(shipment_id)

        return Response({
            "success": True,
            "data": response
        })        
        
        


import logging
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from django.db import IntegrityError, transaction
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

# Use your existing project imports:
# from .models import ShipOrder, ReturnOrder
# from .shiprocket_service import ShiprocketService

logger = logging.getLogger(__name__)


class ReturnOrderAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    MAX_VIDEO_SIZE = 50 * 1024 * 1024

    ALLOWED_VIDEO_TYPES = {
        "video/mp4",
        "video/quicktime",
        "video/webm",
    }

    @staticmethod
    def numeric_value(value):
        """
        Product weight is expected in kg.
        Dimensions are expected in cm.
        """
        if value is None:
            return Decimal("0")

        match = re.search(
            r"\d+(?:\.\d+)?",
            str(value)
        )

        if not match:
            return Decimal("0")

        return Decimal(match.group())

    @staticmethod
    def extract_response_data(response):
        """
        Handles ShiprocketService response:
        {
            "success": True,
            "status_code": 200,
            "data": {...}
        }
        """
        data = response.get("data", {})

        if not isinstance(data, dict):
            return {}

        if isinstance(data.get("data"), dict):
            return data["data"]

        return data

    @staticmethod
    def extract_error(response):
        error = (
            response.get("error")
            or response.get("message")
            or response.get("data")
            or "Shiprocket request failed."
        )

        if isinstance(error, dict):
            return str(
                error.get("message")
                or error.get("error")
                or error
            )

        return str(error)

    def post(self, request):

        # ================================================
        # 1. REQUEST DATA
        # ================================================

        order_id = request.data.get("order_id")

        reason = str(
            request.data.get("reason") or ""
        ).strip().upper()

        reason_note = str(
            request.data.get("reason_note") or ""
        ).strip()

        upi_id = str(
            request.data.get("upi_id") or ""
        ).strip()

        video = request.FILES.get("video")

        try:
            quantity = int(
                request.data.get("quantity", 1)
            )
        except (ValueError, TypeError):
            return Response({
                "success": False,
                "message": "Invalid return quantity."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not order_id:
            return Response({
                "success": False,
                "message": "Order ID is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if quantity <= 0:
            return Response({
                "success": False,
                "message": "Quantity must be greater than zero."
            }, status=status.HTTP_400_BAD_REQUEST)

        # COD and PREPAID both require UPI.
        if not upi_id:
            return Response({
                "success": False,
                "message": "UPI ID is required for all returns."
            }, status=status.HTTP_400_BAD_REQUEST)

        if (
            len(upi_id) > 100
            or not re.fullmatch(
                r"[A-Za-z0-9._-]{2,}@[A-Za-z0-9.-]{2,}",
                upi_id
            )
        ):
            return Response({
                "success": False,
                "message": "Enter a valid UPI ID."
            }, status=status.HTTP_400_BAD_REQUEST)

        valid_reasons = {
            key for key, _ in
            ReturnOrder.RETURN_REASON_CHOICES
        }

        if reason not in valid_reasons:
            return Response({
                "success": False,
                "message": "Invalid return reason."
            }, status=status.HTTP_400_BAD_REQUEST)

            
import base64
import logging

from io import BytesIO
from decimal import Decimal
from urllib.parse import urlencode

import qrcode

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAdminUser
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import ReturnOrder


logger = logging.getLogger(__name__)


class ReturnOrderListAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminUser]

    def post(self, request):

        try:

            return_orders = (
                ReturnOrder.objects
                .select_related(
                    "order",
                    "order__product",
                    "order__company",
                    "order__address"
                )
                .order_by("-id")
            )

            data = []

            for return_order in return_orders:

                order = return_order.order

                upi_qr = None

                upi_id = (
                    return_order.UPI_ID.strip()
                    if return_order.UPI_ID
                    else None
                )

                refund_amount = return_order.refund_amount

                # Generate QR using UPI ID and refund amount.
                if (
                    upi_id
                    and refund_amount is not None
                    and refund_amount > Decimal("0.00")
                ):

                    amount = f"{refund_amount:.2f}"

                    qr_data = "upi://pay?" + urlencode({
                        "pa": upi_id,
                        "am": amount,
                        "cu": "INR"
                    })

                    qr = qrcode.QRCode(
                        version=None,
                        error_correction=(
                            qrcode.constants.ERROR_CORRECT_M
                        ),
                        box_size=10,
                        border=4,
                    )

                    qr.add_data(qr_data)
                    qr.make(fit=True)

                    qr_image = qr.make_image(
                        fill_color="black",
                        back_color="white"
                    ).convert("RGB")

                    with BytesIO() as buffer:

                        qr_image.save(
                            buffer,
                            format="PNG"
                        )

                        upi_qr = base64.b64encode(
                            buffer.getvalue()
                        ).decode("utf-8")

                data.append({

                    "return_id": return_order.id,
                    "return_number": return_order.return_number,

                    "order_id": order.id,
                    "order_number": order.order_number,

                    "product": (
                        order.product.name
                        if order.product
                        else None
                    ),

                    "quantity": return_order.quantity,
                    "reason": return_order.reason,
                    "reason_note": return_order.reason_note,

                    "refund_amount": str(refund_amount),
                    "currency": "INR",
                    "upi_id": upi_id,
                    "upi_qr": upi_qr,

                    "refund_status": return_order.refund_status,

                    "status": return_order.status,
                    "order_status": order.status,

                    "video_url": return_order.video_url,

                    "shiprocket_order_id": (
                        return_order.shiprocket_order_id
                    ),

                    "shipment_id": return_order.shipment_id,
                    "awb_code": return_order.awb_code,

                    "courier_company": (
                        return_order.courier_company
                    ),

                    "tracking_url": return_order.tracking_url,
                    "pickup_status": return_order.pickup_status,

                    "created_at": return_order.created_at,
                    "updated_at": return_order.updated_at,
                })

            return Response(
                {
                    "success": True,
                    "message": (
                        "Return orders fetched successfully."
                    ),
                    "count": len(data),
                    "data": data,
                },
                status=status.HTTP_200_OK
            )

        except Exception:

            logger.exception(
                "Failed to fetch return orders."
            )

            return Response(
                {
                    "success": False,
                    "message": "Failed to fetch return orders.",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )



from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status


class ReturnShiprocketOrderAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        # =====================================================
        # 1. GET RETURN ID
        # =====================================================

        return_id = request.data.get("return_id")

        if not return_id:
            return Response(
                {
                    "success": False,
                    "message": "return_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            return_id = int(return_id)

            if return_id <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return Response(
                {
                    "success": False,
                    "message": "return_id must be a valid positive integer."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # 2. GET RETURN ORDER
        # =====================================================

        try:
            return_order = ReturnOrder.objects.select_related(
                "order",
                "order__product",
                "order__company",
                "order__address",
                "order__user"
            ).get(id=return_id)

        except ReturnOrder.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": "Return order not found.",
                    "return_id": return_id
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # =====================================================
        # 3. PREVENT DUPLICATE SHIPMENT
        # =====================================================

        if return_order.shipment_id and str(
            return_order.shipment_id
        ).strip():

            return Response(
                {
                    "success": True,
                    "message": "Return shipment already exists.",
                    "data": {
                        "return_id": return_order.id,
                        "return_number": return_order.return_number,
                        "shiprocket_order_id":
                            return_order.shiprocket_order_id,
                        "shipment_id": return_order.shipment_id,
                        "awb_code": return_order.awb_code,
                        "courier_company":
                            return_order.courier_company,
                        "status": return_order.status
                    }
                },
                status=status.HTTP_200_OK
            )

        # =====================================================
        # 4. ORIGINAL ORDER VALIDATION
        # =====================================================

        order = return_order.order

        if order.status != "DELIVERED":
            return Response(
                {
                    "success": False,
                    "message": "Only delivered orders can be returned.",
                    "current_status": order.status
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        product = order.product
        company = order.company
        customer = order.address
        user = order.user

        # =====================================================
        # 5. VALIDATE PICKUP / DELIVERY DETAILS
        # =====================================================

        if not company.pincode:
            return Response(
                {
                    "success": False,
                    "message": "Company pincode is missing."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not customer.pincode:
            return Response(
                {
                    "success": False,
                    "message": "Customer pincode is missing."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not company.pickup_location:
            return Response(
                {
                    "success": False,
                    "message": "Company pickup_location is missing."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # 6. PRODUCT DIMENSIONS
        # =====================================================

        try:
            length = float(str(product.length).split()[0])
            breadth = float(str(product.width).split()[0])
            height = float(str(product.height).split()[0])
            weight = float(str(product.weight).split()[0])

            if min(length, breadth, height, weight) <= 0:
                raise ValueError(
                    "Dimensions and weight must be greater than zero."
                )

        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            return Response(
                {
                    "success": False,
                    "message": f"Invalid product dimensions/weight: {exc}"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # 7. PRICE AND REFUND AMOUNT
        # =====================================================

        try:
            product_price = (
                product.final_price
                if product.final_price is not None
                else product.price
            )

            price = Decimal(str(product_price))
            refund_amount = Decimal(str(return_order.refund_amount))

            if price < 0 or refund_amount < 0:
                raise InvalidOperation

        except (InvalidOperation, TypeError, ValueError):
            return Response(
                {
                    "success": False,
                    "message": "Invalid product price or refund amount."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # 8. SHIPROCKET RETURN REASON
        # =====================================================

        reason_text = str(
            return_order.reason or ""
        ).strip().lower()

        reason_mapping = {
            "size issue": "size not as expected",
            "wrong size": "size not as expected",
            "size/quantity issue": "size or quantity issues",
            "not fit": "does not fit",
            "does not fit": "does not fit",
            "damaged": "item is damaged",
            "product damaged": "product damaged",
            "wrong item": "received wrong item",
            "wrong product": "received wrong item",
            "defective": "item defective or doesn't work",
            "quality issue": "quality not as expected",
            "quality_issue": "quality not as expected",
            "quality problem": "quality not as expected",
            "changed mind": "changed my mind",
            "no longer needed": "no longer needed",
            "late delivery": "arrived too late",
            "not as described": "not as described",
            "other": "other",
        }

        shiprocket_reason = reason_mapping.get(
            reason_text,
            reason_text
        )

        valid_reasons = {
            "bought by mistake",
            "better price available",
            "performance or quality not adequate",
            "incompatible or not useful",
            "product damaged, but shipping box ok",
            "item arrived too late",
            "missing parts or accessories",
            "both product and shipping box damaged",
            "wrong item was sent",
            "item defective or doesn't work",
            "no longer needed",
            "didn't approve purchase",
            "inaccurate website description",
            "return against replacement",
            "delay refund",
            "delivered late",
            "product does not match description on website",
            "both product & outer box damaged",
            "defective or does not work",
            "product damaged",
            "but outer box damaged",
            "incorrect item delivered",
            "product defective or doesn't work",
            "product performance/quality is not up to my expectations",
            "other",
            "changed my mind",
            "does not fit",
            "size not as expected",
            "item is damaged",
            "received wrong item",
            "parcel damaged on arrival",
            "quality not as expected",
            "missing item or accessories",
            "performance not adequate",
            "not as described",
            "arrived too late",
            "order not received",
            "empty package",
            "wrong item or wrong colour was sent",
            "items or parts missing",
            "size or quantity issues",
            "status as delivered but order not received",
            "n/a",
        }

        if shiprocket_reason not in valid_reasons:
            shiprocket_reason = "other"

        # =====================================================
        # 9. CREATE SHIPROCKET PAYLOAD
        # =====================================================

        return_number = return_order.return_number

        payload = {
            "order_id": return_number,
            "order_date": return_order.created_at.strftime(
                "%Y-%m-%d %H:%M"
            ),

            # Pickup address = Customer
            "pickup_customer_name": (
                customer.full_name or user.name or "Customer"
            ),
            "pickup_last_name": "",
            "pickup_address": customer.address_line1 or "",
            "pickup_address_2": customer.address_line2 or "",
            "pickup_city": customer.city or "",
            "pickup_state": customer.state or "",
            "pickup_country": customer.country or "India",
            "pickup_pincode": customer.pincode,
            "pickup_email": user.email or "",
            "pickup_phone": customer.mobile_no or "",

            # Return destination = Company
            "shipping_customer_name": company.name,
            "shipping_last_name": "",
            "shipping_address": company.address or "",
            "shipping_address_2": "",
            "shipping_city": company.taluka or company.district or "",
            "shipping_state": company.state or "",
            "shipping_country": "India",
            "shipping_pincode": company.pincode,
            "shipping_email": company.email or "",
            "shipping_phone": company.phone_number or "",

            # Product
            "order_items": [
                {
                    "name": product.name,
                    "sku": product.product_code or str(product.id),
                    "units": return_order.quantity,
                    "selling_price": str(price),
                }
            ],

            # Payment
            "payment_method": order.payment_method,
            "sub_total": str(refund_amount),

            # Dimensions
            "length": length,
            "breadth": breadth,
            "height": height,
            "weight": weight,

            # Return reason
            "return_reason": shiprocket_reason,
            "return_reason_note": return_order.reason_note or "",
        }

        print("RETURN SHIPROCKET PAYLOAD:", payload)

        # =====================================================
        # 10. CREATE RETURN SHIPMENT
        # =====================================================

        try:
            response = ShiprocketService.create_return_shipment(payload)

        except Exception as exc:
            print("SHIPROCKET RETURN ERROR:", str(exc))

            return Response(
                {
                    "success": False,
                    "message": "Shiprocket return shipment request failed.",
                    "error": str(exc)
                },
                status=status.HTTP_502_BAD_GATEWAY
            )

        print("SHIPROCKET RETURN RESPONSE:", response)

        if not isinstance(response, dict) or not response.get("success"):
            return Response(
                {
                    "success": False,
                    "message": "Shiprocket return shipment creation failed.",
                    "shiprocket_response": response
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # 11. EXTRACT SHIPROCKET RESPONSE
        # =====================================================

        service_data = response.get("data") or {}

        if not isinstance(service_data, dict):
            service_data = {}

        shipment_data = (
            service_data.get("payload")
            or service_data.get("data")
            or service_data
        )

        if not isinstance(shipment_data, dict):
            shipment_data = {}

        if not shipment_data.get("shipment_id"):
            outer_payload = response.get("payload") or {}

            if isinstance(outer_payload, dict) and outer_payload.get(
                "shipment_id"
            ):
                shipment_data = outer_payload

        shiprocket_status = service_data.get("status")

        if shiprocket_status is None:
            shiprocket_status = response.get("status")

        if str(shiprocket_status) == "0":
            return Response(
                {
                    "success": False,
                    "message": "Shiprocket did not create the return shipment.",
                    "shiprocket_response": response
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        shiprocket_order_id = shipment_data.get("order_id")
        shipment_id = shipment_data.get("shipment_id")
        awb_code = shipment_data.get("awb_code")
        courier_name = (
            shipment_data.get("courier_name")
            or shipment_data.get("courier")
        )

        if not shiprocket_order_id or not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Shiprocket response is missing order_id "
                        "or shipment_id. Database was not updated."
                    ),
                    "shiprocket_response": response
                },
                status=status.HTTP_502_BAD_GATEWAY
            )

        # =====================================================
        # 12. SAVE SHIPMENT DETAILS
        # =====================================================

        try:
            with transaction.atomic():

                return_order.shiprocket_order_id = str(
                    shiprocket_order_id
                )
                return_order.shipment_id = str(shipment_id)
                return_order.awb_code = str(awb_code or "")
                return_order.courier_company = str(courier_name or "")
                return_order.status = "SHIPMENT_CREATED"

                return_order.save(
                    update_fields=[
                        "shiprocket_order_id",
                        "shipment_id",
                        "awb_code",
                        "courier_company",
                        "status",
                        "updated_at",
                    ]
                )

        except Exception as exc:
            print("RETURN ORDER DATABASE SAVE ERROR:", str(exc))

            return Response(
                {
                    "success": False,
                    "message": (
                        "Shiprocket created the shipment, but saving "
                        "the details to the database failed."
                    ),
                    "return_id": return_order.id,
                    "shiprocket_order_id": str(shiprocket_order_id),
                    "shipment_id": str(shipment_id),
                    "awb_code": str(awb_code or ""),
                    "error": str(exc)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        return_order.refresh_from_db()

        # =====================================================
        # 13. SUCCESS RESPONSE
        # =====================================================

        return Response(
            {
                "success": True,
                "message": "Return shipment created and saved successfully.",
                "data": {
                    "return_id": return_order.id,
                    "return_number": return_order.return_number,
                    "shiprocket_order_id":
                        return_order.shiprocket_order_id,
                    "shipment_id": return_order.shipment_id,
                    "awb_code": return_order.awb_code,
                    "courier_company": return_order.courier_company,
                    "status": return_order.status,
                },
                "shiprocket_response": response,
            },
            status=status.HTTP_201_CREATED
        )


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import ReturnOrder


class ReturnShiprocketOrderListAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminOrSupport]

    def post(self, request):

        try:
            # -----------------------------------------
            # FETCH ALL RETURN ORDERS
            # -----------------------------------------
            return_orders = (
                ReturnOrder.objects
                .select_related(
                    "order",
                    "order__product",
                    "order__company",
                    "order__address"
                )
                .order_by("-created_at")
            )

            data = []

            for return_order in return_orders:

                order = return_order.order
                product = order.product if order else None

                data.append({

                    # -----------------------------------------
                    # RETURN DETAILS
                    # -----------------------------------------
                    "return_id": return_order.id,

                    "return_number": (
                        return_order.return_number
                        if getattr(
                            return_order,
                            "return_number",
                            None
                        )
                        else None
                    ),

                    # -----------------------------------------
                    # ORIGINAL ORDER DETAILS
                    # -----------------------------------------
                    "order_id": (
                        order.id
                        if order
                        else None
                    ),

                    "order_status": (
                        order.status
                        if order
                        else None
                    ),

                    "payment_method": (
                        order.payment_method
                        if order
                        else None
                    ),

                    # -----------------------------------------
                    # PRODUCT DETAILS
                    # -----------------------------------------
                    "product_id": (
                        product.id
                        if product
                        else None
                    ),

                    "product_name": (
                        product.name
                        if product
                        else None
                    ),

                    # -----------------------------------------
                    # RETURN INFORMATION
                    # -----------------------------------------
                    "quantity": return_order.quantity,

                    "reason": return_order.reason,

                    "reason_note": getattr(
                        return_order,
                        "reason_note",
                        ""
                    ),

                    "refund_amount": (
                        str(return_order.refund_amount)
                        if return_order.refund_amount is not None
                        else None
                    ),

                    # -----------------------------------------
                    # SHIPROCKET DETAILS
                    # -----------------------------------------
                    "shiprocket_order_id": (
                        return_order.shiprocket_order_id
                        if getattr(
                            return_order,
                            "shiprocket_order_id",
                            None
                        )
                        else None
                    ),

                    "shipment_id": (
                        return_order.shipment_id
                        if getattr(
                            return_order,
                            "shipment_id",
                            None
                        )
                        else None
                    ),

                    "awb_code": (
                        return_order.awb_code
                        if getattr(
                            return_order,
                            "awb_code",
                            None
                        )
                        else None
                    ),

                    "courier_company": (
                        return_order.courier_company
                        if getattr(
                            return_order,
                            "courier_company",
                            None
                        )
                        else None
                    ),

                    "status": (
                        return_order.status
                        if getattr(
                            return_order,
                            "status",
                            None
                        )
                        else None
                    ),

                    # -----------------------------------------
                    # DATE / TIME
                    # -----------------------------------------
                    "created_at": (
                        return_order.created_at.isoformat()
                        if getattr(
                            return_order,
                            "created_at",
                            None
                        )
                        else None
                    ),

                    "updated_at": (
                        return_order.updated_at.isoformat()
                        if getattr(
                            return_order,
                            "updated_at",
                            None
                        )
                        else None
                    ),
                })

            # -----------------------------------------
            # SUCCESS RESPONSE
            # -----------------------------------------
            return Response(
                {
                    "success": True,
                    "message": "Return shipment list fetched successfully.",
                    "count": len(data),
                    "data": data
                },
                status=status.HTTP_200_OK
            )

        except Exception as exc:

            # -----------------------------------------
            # ERROR RESPONSE
            # -----------------------------------------
            return Response(
                {
                    "success": False,
                    "message": "Failed to fetch return shipment list.",
                    "error": str(exc)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        
import re

from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from state.services.shiprocket import ShiprocketService

# तुझ्या actual app मधून import कर:
# from your_app.models import ReturnOrder


class AssignReturnAWBAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        return_id = request.data.get("return_id")

        if not return_id:
            return Response(
                {
                    "success": False,
                    "message": "return_id is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            return_order = ReturnOrder.objects.select_related(
                "order"
            ).get(
                id=return_id,
                order__user=request.user,
            )

        except ReturnOrder.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": "Return order not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        # ------------------------------------------
        # 1. AWB आधीच database मध्ये असेल तर तोच द्या
        # ------------------------------------------
        if return_order.awb_code:
            return Response(
                {
                    "success": True,
                    "message": "Return AWB already assigned.",
                    "data": {
                        "return_id": return_order.id,
                        "return_number": return_order.return_number,
                        "shipment_id": return_order.shipment_id,
                        "awb_code": return_order.awb_code,
                        "courier_company": return_order.courier_company,
                        "status": return_order.status,
                    },
                },
                status=status.HTTP_200_OK,
            )

        if not return_order.shipment_id:
            return Response(
                {
                    "success": False,
                    "message": (
                        "shipment_id is missing. "
                        "Create the return shipment first."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ------------------------------------------
        # 2. Shiprocket AWB assignment
        # ------------------------------------------
        try:
            response_data = ShiprocketService.assign_return_awb(
                shipment_id=return_order.shipment_id
            )

        except Exception as exc:
            return Response(
                {
                    "success": False,
                    "message": "Shiprocket AWB assignment request failed.",
                    "error": str(exc),
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        shiprocket_data = response_data.get("data", {})

        # Response structure can vary by Shiprocket response.
        nested_data = (
            shiprocket_data.get("response", {}).get("data", {})
        )

        awb_code = (
            shiprocket_data.get("awb_code")
            or shiprocket_data.get("response", {}).get("awb_code")
            or nested_data.get("awb_code")
        )

        courier_company = (
            shiprocket_data.get("courier_name")
            or shiprocket_data.get("response", {}).get("courier_name")
            or nested_data.get("courier_name")
        )

        # ------------------------------------------
        # 3. Already assigned AWB error handle करा
        # Example:
        # AWB is already assigned with awb - 1504877691654
        # and status - PICKUP GENERATED
        # ------------------------------------------
        error_message = (
            nested_data.get("awb_assign_error")
            or shiprocket_data.get("message")
            or response_data.get("message")
            or ""
        )

        if not awb_code and "already assigned" in error_message.lower():

            match = re.search(
                r"awb\s*-\s*([A-Za-z0-9]+)",
                error_message,
                re.IGNORECASE,
            )

            if match:
                awb_code = match.group(1)

        # ------------------------------------------
        # 4. AWB उपलब्ध असल्यास database मध्ये save करा
        # ------------------------------------------
        if awb_code:

            with transaction.atomic():

                return_order.awb_code = str(awb_code)

                if courier_company:
                    return_order.courier_company = courier_company
                elif not return_order.courier_company:
                    # Known courier ID from the supplied response.
                    if str(nested_data.get("courier_id", "")) == "138":
                        return_order.courier_company = (
                            "Delhivery Reverse Surface 5kg"
                        )

                # तुझ्या model मध्ये valid status choices असतील,
                # तर त्यातील योग्य status वापर.
                # Existing status आधीच PICKUP GENERATED असल्यास
                # तो overwrite करण्याची गरज नाही.
                current_status = str(
                    return_order.status or ""
                ).upper()

                if not current_status or current_status in {
                    "PENDING",
                    "CREATED",
                    "SHIPMENT_CREATED",
                }:
                    return_order.status = "PICKUP_PENDING"

                return_order.save(
                    update_fields=[
                        "awb_code",
                        "courier_company",
                        "status",
                    ]
                )

            return Response(
                {
                    "success": True,
                    "message": (
                        "Return AWB is available and saved successfully."
                    ),
                    "data": {
                        "return_id": return_order.id,
                        "return_number": return_order.return_number,
                        "shipment_id": return_order.shipment_id,
                        "awb_code": return_order.awb_code,
                        "courier_company": return_order.courier_company,
                        "status": return_order.status,
                    },
                    "shiprocket": response_data,
                },
                status=status.HTTP_200_OK,
            )

        # ------------------------------------------
        # 5. AWB मिळाला नाही तर error द्या
        # ------------------------------------------
        return Response(
            {
                "success": False,
                "message": "Return AWB assignment failed.",
                "shiprocket": response_data,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
        
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from django.db import transaction

from .models import ReturnOrder
from state.services.shiprocket import ShiprocketService


class ReturnPickupRequestAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):

        return_id = request.data.get("return_id")

        # 1. Validate return_id
        if not return_id:
            return Response(
                {
                    "success": False,
                    "message": "return_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # 2. Get return order for logged-in user
        try:
            return_order = (
                ReturnOrder.objects
                .select_for_update()
                .select_related("order")
                .get(
                    id=return_id,
                    order__user=request.user
                )
            )

        except ReturnOrder.DoesNotExist:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Return order not found "
                        "or you do not have permission."
                    )
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # 3. Validate shipment ID
        shipment_id = getattr(
            return_order,
            "shipment_id",
            None
        )

        if not shipment_id:
            return Response(
                {
                    "success": False,
                    "message": (
                        "shipment_id is missing. "
                        "Please assign return AWB first."
                    ),
                    "data": {
                        "return_id": return_order.id,
                        "return_number": getattr(
                            return_order,
                            "return_number",
                            None
                        )
                    }
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # 4. Validate return AWB
        awb_code = getattr(
            return_order,
            "awb_code",
            None
        )

        if not awb_code:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Return AWB is not assigned. "
                        "Please assign AWB first."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # 5. Send pickup request to Shiprocket
        result = ShiprocketService.request_return_pickup(
            shipment_id=shipment_id
        )

        if not result.get("success"):
            return Response(
                {
                    "success": False,
                    "message": "Shiprocket pickup request failed.",
                    "source": "shiprocket_api",
                    "data": result.get("data"),
                    "error": result.get("error")
                },
                status=(
                    status.HTTP_502_BAD_GATEWAY
                    if result.get("status_code") == 502
                    else status.HTTP_400_BAD_REQUEST
                )
            )

        # 6. Save pickup status only if the model has this field.
        # Do not mark the return as PICKED_UP here.
        already_queued = result.get("already_queued", False)

        if hasattr(return_order, "pickup_status"):
            return_order.pickup_status = (
                "Already in Pickup Queue"
                if already_queued
                else "Requested"
            )
            return_order.save(
                update_fields=["pickup_status"]
            )

        # 7. Return success response
        return Response(
            {
                "success": True,
                "message": (
                    "Pickup request is already in the "
                    "Shiprocket queue."
                    if already_queued
                    else "Return pickup request submitted successfully."
                ),
                "data": {
                    "return_id": return_order.id,
                    "return_number": getattr(
                        return_order,
                        "return_number",
                        None
                    ),
                    "shipment_id": str(shipment_id),
                    "awb_code": str(awb_code),
                    "pickup_status": (
                        "Already in Pickup Queue"
                        if already_queued
                        else "Requested"
                    ),
                    "shiprocket_response": result.get("data")
                }
            },
            status=status.HTTP_200_OK
        )
class TrackReturnShipmentAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        return_id = request.data.get(
            "return_id"
        )

        if not return_id:

            return Response(
                {
                    "success": False,
                    "message": "return_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # GET RETURN
        # =====================================================

        try:

            return_order = ReturnOrder.objects.select_related(
                "order"
            ).get(
                id=return_id,
                order__user=request.user
            )

        except ReturnOrder.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Return order not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # =====================================================
        # SHIPMENT ID
        # =====================================================

        if not return_order.shipment_id:

            return Response(
                {
                    "success": False,
                    "message": "Return shipment ID not found."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =====================================================
        # TRACK SHIPMENT
        # =====================================================

        response = (
            ShiprocketService.track_return_shipment(
                return_order.shipment_id
            )
        )

        print("RETURN TRACK RESPONSE:")
        print(response)

        if not response.get("success"):

            return Response(
                {
                    "success": False,
                    "message": (
                        "Unable to track return shipment."
                    ),
                    "shiprocket": response
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        data = response.get(
            "data",
            {}
        )

        # =====================================================
        # SAVE TRACKING
        # =====================================================

        return_order.tracking_data = data

        # =====================================================
        # STATUS DETECTION
        # =====================================================

        tracking_status = ""

        try:

            tracking_data = (
                data.get("tracking_data", {})
            )

            shipment_track = (
                tracking_data.get(
                    "shipment_track",
                    []
                )
            )

            if shipment_track:

                tracking_status = (
                    shipment_track[0].get(
                        "current_status",
                        ""
                    )
                )

        except Exception:

            tracking_status = ""

        # =====================================================
        # LOCAL STATUS
        # =====================================================

        if tracking_status:

            status_upper = (
                tracking_status.upper()
            )

            if "DELIVERED" in status_upper:

                return_order.status = (
                    "RECEIVED"
                )

            elif "TRANSIT" in status_upper:

                return_order.status = (
                    "IN_TRANSIT"
                )

            elif "PICKED" in status_upper:

                return_order.status = (
                    "PICKED_UP"
                )

        return_order.save()

        # =====================================================
        # RESPONSE
        # =====================================================

        return Response(
            {
                "success": True,

                "message":
                    "Return shipment tracked successfully.",

                "data": {

                    "return_id":
                        return_order.id,

                    "return_number":
                        return_order.return_number,

                    "shipment_id":
                        return_order.shipment_id,

                    "awb_code":
                        return_order.awb_code,

                    "courier_company":
                        return_order.courier_company,

                    "status":
                        return_order.status,

                    "tracking_status":
                        tracking_status,

                    "tracking_data":
                        data
                }
            }
        )        
        
        
        
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import ShipOrder

from .models import PackingVideo
from .serializers import PackingVideoSerializer
from .s3_upload import upload_video_to_s3


class PackingVideoCreateAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):

        try:
            # ==============================
            # ORDER ID
            # ==============================

            order_id = request.data.get("order")

            if not order_id:
                return Response(
                    {
                        "success": False,
                        "message": "Order ID is required."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==============================
            # CHECK ORDER
            # ==============================

            try:
                order = ShipOrder.objects.get(
                    id=order_id
                )
            except ShipOrder.DoesNotExist:
                return Response(
                    {
                        "success": False,
                        "message": "Order not found."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # ==============================
            # GET VIDEO
            # ==============================

            video = request.FILES.get("video")

            if not video:
                return Response(
                    {
                        "success": False,
                        "message": "Packing video is required."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==============================
            # VIDEO TYPE VALIDATION
            # ==============================

            allowed_types = [
                "video/mp4",
                "video/mpeg",
                "video/quicktime",
                "video/x-msvideo",
                "video/webm",
            ]

            if video.content_type not in allowed_types:
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Invalid video format. "
                            "Allowed formats: MP4, MPEG, MOV, AVI, WEBM."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==============================
            # VIDEO SIZE
            # Maximum 200 MB
            # ==============================

            max_size = 500 * 1024 * 1024

            if video.size > max_size:
                return Response(
                    {
                        "success": False,
                        "message": "Video size cannot exceed 200 MB."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==============================
            # UPLOAD TO S3
            # ==============================

            video_url = upload_video_to_s3(
                video,
                folder=f"packing-videos/{order.order_number}"
            )

            # ==============================
            # SAVE DATABASE
            # ==============================

            packing_video = PackingVideo.objects.create(
                order=order,
                uploaded_by=request.user,
                s3_video=video_url
            )

            # ==============================
            # SERIALIZER
            # ==============================

            serializer = PackingVideoSerializer(
                packing_video
            )

            return Response(
                {
                    "success": True,
                    "message": "Packing video uploaded successfully.",
                    "data": serializer.data
                },
                status=status.HTTP_201_CREATED
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Failed to upload packing video.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )        
            
class PackingVideoRetrieveAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):

        try:

            # ==============================
            # GET ORDER ID
            # ==============================

            order_id = request.data.get("order_id")

            if not order_id:
                return Response(
                    {
                        "success": False,
                        "message": "Order ID is required."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ==============================
            # GET LATEST PACKING VIDEO
            # ==============================

            packing_video = PackingVideo.objects.filter(
                order_id=order_id
            ).select_related(
                "order",
                "uploaded_by"
            ).order_by(
                "-id"
            ).first()

            if not packing_video:
                return Response(
                    {
                        "success": False,
                        "message": "Packing video not found for this order."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # ==============================
            # SERIALIZER
            # ==============================

            serializer = PackingVideoSerializer(
                packing_video
            )

            return Response(
                {
                    "success": True,
                    "message": "Packing video retrieved successfully.",
                    "data": serializer.data
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Failed to retrieve packing video.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
            




class ShippingRateLocationAPIView(APIView):
    # Stays public (pincode estimate) but limited per user/IP.
    throttle_classes = [ShippingRateThrottle]

    def post(self, request):

        pickup_postcode = request.data.get("pickup_postcode")
        delivery_postcode = request.data.get("delivery_postcode")
        weight = request.data.get("weight")
        length = request.data.get("length")
        breadth = request.data.get("breadth")
        height = request.data.get("height")
        payment_method = request.data.get("payment_method")
        declared_value = request.data.get("declared_value")

        # ==========================================
        # VALIDATION
        # ==========================================

        required_fields = {
            "pickup_postcode": pickup_postcode,
            "delivery_postcode": delivery_postcode,
            "weight": weight,
            "length": length,
            "breadth": breadth,
            "height": height,
            "payment_method": payment_method,
            "declared_value": declared_value,
        }

        missing_fields = [
            field
            for field, value in required_fields.items()
            if value is None or value == ""
        ]

        if missing_fields:
            return Response(
                {
                    "success": False,
                    "message": "Required fields are missing.",
                    "missing_fields": missing_fields,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ==========================================
        # PAYMENT METHOD VALIDATION
        # ==========================================

        payment_method = str(payment_method).strip().upper()

        if payment_method not in ["COD", "PREPAID"]:
            return Response(
                {
                    "success": False,
                    "message": "payment_method must be COD or PREPAID.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        cod = 1 if payment_method == "COD" else 0

        # ==========================================
        # FETCH SHIPROCKET SHIPPING RATES
        # ==========================================

        try:
            data = get_shipping_rates(
                pickup_postcode=pickup_postcode,
                delivery_postcode=delivery_postcode,
                weight=weight,
                length=length,
                breadth=breadth,
                height=height,
                cod=cod,
                declared_value=declared_value,
            )

            courier_data = (
                data.get("data", {})
                .get("available_courier_companies", [])
            )

            # ==========================================
            # FILTER SURFACE COURIERS ONLY
            # ==========================================

            surface_couriers = [
                courier
                for courier in courier_data
                if "surface" in str(
                    courier.get("courier_name", "")
                ).lower()
                and courier.get("rate") is not None
            ]

            if not surface_couriers:
                return Response(
                    {
                        "success": False,
                        "message": "No Surface courier available for this route.",
                        "courier": None,
                    },
                    status=status.HTTP_200_OK,
                )

            # ==========================================
            # SELECT LOWEST RATE SURFACE COURIER
            # ==========================================

            best_courier = min(
                surface_couriers,
                key=lambda courier: float(courier["rate"]),
            )

            # ==========================================
            # SINGLE COURIER RESPONSE
            # ==========================================

            courier_response = {
                "courier_id": best_courier.get(
                    "courier_company_id"
                ),
                "courier_name": best_courier.get(
                    "courier_name"
                ),
                "rate": best_courier.get("rate"),
                "freight_charge": best_courier.get(
                    "freight_charge"
                ),
                "cod_charges": best_courier.get(
                    "cod_charges"
                ),
                "estimated_delivery_days": best_courier.get(
                    "estimated_delivery_days"
                ),
                "etd": best_courier.get("etd"),
                "rating": best_courier.get("rating"),
            }

            return Response(
                {
                    "success": True,
                    "message": "Surface shipping rate fetched successfully.",
                    "payment_method": payment_method,
                    "courier": courier_response,
                },
                status=status.HTTP_200_OK,
            )

        except requests.exceptions.RequestException:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Unable to connect to Shiprocket or fetch rates."
                    ),
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        except (TypeError, ValueError):
            return Response(
                {
                    "success": False,
                    "message": "Invalid shipping rate returned by Shiprocket.",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        except Exception as e:
            return Response(
                {
                    "success": False,
                    "message": "Unable to fetch shipping rates.",
                    "error": str(e),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
            
            
            



# class ShiprocketWebhookAPIView(APIView):

#     # --------------------------------------------------
#     # WEBHOOK IS PUBLIC
#     # AUTHENTICATION IS DONE USING x-api-key
#     # --------------------------------------------------

#     authentication_classes = []
#     permission_classes = [AllowAny]

#     @transaction.atomic
#     def post(self, request):

#         # ==================================================
#         # 1. VERIFY WEBHOOK TOKEN
#         # ==================================================

#         expected_token = getattr(
#             settings,
#             "SHIPROCKET_WEBHOOK_TOKEN",
#             ""
#         )

#         expected_token = str(
#             expected_token
#         ).strip()

#         received_token = request.headers.get(
#             "x-api-key",
#             ""
#         )

#         received_token = str(
#             received_token
#         ).strip()

#         # ----------------------------------------------
#         # Invalid token
#         # ----------------------------------------------

#         if (
#             not expected_token
#             or not received_token
#             or not secrets.compare_digest(
#                 received_token,
#                 expected_token
#             )
#         ):

#             logger.warning(
#                 "Invalid Shiprocket webhook authentication"
#             )

#             return Response(
#                 {
#                     "success": False,
#                     "message": "Invalid webhook token"
#                 },
#                 status=status.HTTP_401_UNAUTHORIZED
#             )

#         # ==================================================
#         # 2. READ REQUEST PAYLOAD
#         # ==================================================

#         payload = request.data

#         logger.info(
#             "Shiprocket webhook received"
#         )

#         logger.info(
#             "Webhook payload: %s",
#             payload
#         )

#         # ----------------------------------------------
#         # Payload must be dictionary
#         # ----------------------------------------------

#         if not isinstance(payload, dict):

#             logger.warning(
#                 "Invalid webhook payload format"
#             )

#             return Response(
#                 {
#                     "success": True,
#                     "message": "Webhook received."
#                 },
#                 status=status.HTTP_200_OK
#             )

#         # ==================================================
#         # 3. HANDLE NESTED DATA
#         # ==================================================

#         data = payload

#         nested_data = payload.get(
#             "data"
#         )

#         if isinstance(
#             nested_data,
#             dict
#         ):

#             data = {
#                 **payload,
#                 **nested_data
#             }

#         logger.info(
#             "Processed webhook data: %s",
#             data
#         )

#         # ==================================================
#         # 4. EXTRACT ORDER REFERENCE
#         # ==================================================

#         order_reference = (
#             data.get("channel_order_id")
#             or data.get("channel_order_number")
#             or data.get("order_number")
#             or data.get("order_id")
#         )

#         # Convert to string
#         if order_reference is not None:

#             order_reference = str(
#                 order_reference
#             ).strip()

#         # ==================================================
#         # 5. EXTRACT SHIPROCKET ORDER ID
#         # ==================================================

#         shiprocket_order_id = (
#             data.get("sr_order_id")
#             or data.get("shiprocket_order_id")
#             or data.get("shipment_order_id")
#         )

#         if shiprocket_order_id is not None:

#             shiprocket_order_id = str(
#                 shiprocket_order_id
#             ).strip()

#         # ==================================================
#         # 6. EXTRACT AWB
#         # ==================================================

#         awb_code = (
#             data.get("awb")
#             or data.get("awb_code")
#             or data.get("awb_number")
#         )

#         if awb_code is not None:

#             awb_code = str(
#                 awb_code
#             ).strip()

#         # ==================================================
#         # 7. EXTRACT COURIER
#         # ==================================================

#         courier_name = (
#             data.get("courier_name")
#             or data.get("courier_company")
#             or data.get("courier")
#         )

#         if courier_name is not None:

#             courier_name = str(
#                 courier_name
#             ).strip()

#         # ==================================================
#         # 8. EXTRACT CURRENT STATUS
#         # ==================================================

#         current_status = (
#             data.get("current_status")
#             or data.get("shipment_status")
#             or data.get("status")
#         )

#         # --------------------------------------------------
#         # Sometimes status can be nested
#         # --------------------------------------------------

#         if not current_status:

#             shipment_data = data.get(
#                 "shipment"
#             )

#             if isinstance(
#                 shipment_data,
#                 dict
#             ):

#                 current_status = (
#                     shipment_data.get(
#                         "current_status"
#                     )
#                     or shipment_data.get(
#                         "shipment_status"
#                     )
#                     or shipment_data.get(
#                         "status"
#                     )
#                 )

#         # ==================================================
#         # 9. IF STATUS MISSING
#         # ==================================================

#         if not current_status:

#             logger.warning(
#                 "Webhook received but shipment status is missing."
#             )

#             return Response(
#                 {
#                     "success": True,
#                     "message": "Webhook received, but shipment status is missing."
#                 },
#                 status=status.HTTP_200_OK
#             )

#         # ==================================================
#         # 10. NORMALIZE STATUS
#         # ==================================================

#         shiprocket_status = str(
#             current_status
#         ).strip().upper()

#         shiprocket_status = (
#             shiprocket_status
#             .replace("_", " ")
#             .replace("-", " ")
#         )

#         # ==================================================
#         # 11. STATUS MAPPING
#         # ==================================================

#         status_map = {

#             # ------------------------------------------
#             # Pending
#             # ------------------------------------------

#             "NEW": "PENDING",
#             "PENDING": "PENDING",

#             # ------------------------------------------
#             # Confirmed
#             # ------------------------------------------

#             "CONFIRMED": "CONFIRMED",
#             "ORDER CONFIRMED": "CONFIRMED",
#             "INVOICED": "CONFIRMED",

#             # ------------------------------------------
#             # Packed
#             # ------------------------------------------

#             "READY TO SHIP": "PACKED",
#             "READY TO SHIP ": "PACKED",
#             "PACKED": "PACKED",
#             "PICKUP SCHEDULED": "PACKED",
#             "PICKUP GENERATED": "PACKED",
#             "PICKUP QUEUED": "PACKED",

#             # ------------------------------------------
#             # Shipped
#             # ------------------------------------------

#             "SHIPPED": "SHIPPED",
#             "PICKED UP": "SHIPPED",
#             "IN TRANSIT": "SHIPPED",
#             "DISPATCHED": "SHIPPED",

#             # ------------------------------------------
#             # Out For Delivery
#             # ------------------------------------------

#             "OUT FOR DELIVERY": "OUT_FOR_DELIVERY",

#             # ------------------------------------------
#             # Delivered
#             # ------------------------------------------

#             "DELIVERED": "DELIVERED",

#             # ------------------------------------------
#             # Cancelled
#             # ------------------------------------------

#             "CANCELLED": "CANCELLED",
#             "CANCELED": "CANCELLED",
#             "ORDER CANCELLED": "CANCELLED",
#             "ORDER CANCELED": "CANCELLED",

#             # ------------------------------------------
#             # Return Requested
#             # ------------------------------------------

#             "RETURN PENDING": "RETURN_REQUESTED",
#             "RETURN REQUESTED": "RETURN_REQUESTED",
#             "RETURN INITIATED": "RETURN_REQUESTED",
#             "RTO INITIATED": "RETURN_REQUESTED",

#             # ------------------------------------------
#             # Return Pickup
#             # ------------------------------------------

#             "RETURN PICKUP QUEUED": "RETURN_PICKUP",
#             "RETURN PICKUP": "RETURN_PICKUP",
#             "OUT FOR PICKUP": "RETURN_PICKUP",

#             # ------------------------------------------
#             # Return In Transit
#             # ------------------------------------------

#             "RETURN IN TRANSIT": "RETURN_IN_TRANSIT",
#             "RTO IN TRANSIT": "RETURN_IN_TRANSIT",

#             # ------------------------------------------
#             # Returned
#             # ------------------------------------------

#             "RETURNED": "RETURNED",
#             "RETURN DELIVERED": "RETURNED",
#             "RTO DELIVERED": "RETURNED",
#         }

#         new_status = status_map.get(
#             shiprocket_status
#         )

#         # ==================================================
#         # 12. STATUS NOT MAPPED
#         # ==================================================

#         if not new_status:

#             logger.warning(
#                 "Unmapped Shiprocket status: %s",
#                 shiprocket_status
#             )

#             return Response(
#                 {
#                     "success": True,
#                     "message": "Webhook received; status is not mapped.",
#                     "shiprocket_status": shiprocket_status
#                 },
#                 status=status.HTTP_200_OK
#             )

#         # ==================================================
#         # 13. FIND ORDER
#         # ==================================================

#         query = Q()

#         # ------------------------------------------
#         # QNX Mart order number
#         # ------------------------------------------

#         if order_reference:

#             query |= Q(
#                 order_number=str(
#                     order_reference
#                 )
#             )

#         # ------------------------------------------
#         # Shiprocket order ID
#         # ------------------------------------------

#         if shiprocket_order_id:

#             query |= Q(
#                 shipment__shiprocket_order_id=str(
#                     shiprocket_order_id
#                 )
#             )

#         # ------------------------------------------
#         # AWB
#         # ------------------------------------------

#         if awb_code:

#             query |= Q(
#                 shipment__awb_code=str(
#                     awb_code
#                 )
#             )

#         # ==================================================
#         # 14. NO REFERENCE
#         # ==================================================

#         if not query:

#             logger.warning(
#                 "Webhook has no order reference, "
#                 "Shiprocket order ID or AWB."
#             )

#             return Response(
#                 {
#                     "success": True,
#                     "message": "Webhook received; order reference is missing."
#                 },
#                 status=status.HTTP_200_OK
#             )

#         # ==================================================
#         # 15. GET ORDER
#         # ==================================================

#         order = (
#             ShipOrder.objects
#             .select_for_update()
#             .filter(query)
#             .distinct()
#             .first()
#         )

#         # ==================================================
#         # 16. ORDER NOT FOUND
#         # ==================================================

#         if not order:

#             logger.warning(
#                 "Matching ShipOrder not found. "
#                 "Order Reference=%s, "
#                 "Shiprocket Order ID=%s, "
#                 "AWB=%s",
#                 order_reference,
#                 shiprocket_order_id,
#                 awb_code
#             )

#             # ------------------------------------------
#             # IMPORTANT
#             # Return 200 to Shiprocket
#             # ------------------------------------------

#             return Response(
#                 {
#                     "success": True,
#                     "message": "Webhook received, but matching order was not found.",
#                     "order_reference": order_reference,
#                     "shiprocket_order_id": shiprocket_order_id,
#                     "awb_code": awb_code
#                 },
#                 status=status.HTTP_200_OK
#             )

#         # ==================================================
#         # 17. OLD STATUS
#         # ==================================================

#         old_status = order.status

#         update_fields = []

#         # ==================================================
#         # 18. UPDATE STATUS
#         # ==================================================

#         if order.status != new_status:

#             order.status = new_status

#             update_fields.append(
#                 "status"
#             )

#         # ==================================================
#         # 19. UPDATE COURIER
#         # ==================================================

#         if courier_name:

#             if order.courier_name != courier_name:

#                 order.courier_name = courier_name

#                 update_fields.append(
#                     "courier_name"
#                 )

#         # ==================================================
#         # 20. SAVE
#         # ==================================================

#         if update_fields:

#             update_fields.append(
#                 "updated_at"
#             )

#             order.save(
#                 update_fields=update_fields
#             )

#         # ==================================================
#         # 21. LOG
#         # ==================================================

#         logger.info(
#             "QNX Mart order status synchronized | "
#             "Order=%s | Old=%s | New=%s",
#             order.order_number,
#             old_status,
#             order.status
#         )

#         # ==================================================
#         # 22. SUCCESS RESPONSE
#         # ==================================================

#         return Response(
#             {
#                 "success": True,
#                 "message": "Order status synchronized successfully.",
#                 "order_id": order.id,
#                 "order_number": order.order_number,
#                 "old_status": old_status,
#                 "new_status": order.status,
#                 "courier_name": order.courier_name
#             },
#             status=status.HTTP_200_OK
#         )
        

import logging
import secrets

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ShipOrder


logger = logging.getLogger(__name__)


class ShiprocketWebhookAPIView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):

        # ---------------------------------------------
        # 1. Verify webhook token
        # ---------------------------------------------
        expected_token = str(
            getattr(settings, "SHIPROCKET_WEBHOOK_TOKEN", "")
        ).strip()

        received_token = str(
            request.headers.get("x-api-key", "")
        ).strip()

        if (
            not expected_token
            or not received_token
            or not secrets.compare_digest(
                received_token,
                expected_token
            )
        ):
            logger.warning("Invalid Shiprocket webhook authentication.")

            return Response(
                {
                    "success": False,
                    "message": "Invalid webhook token."
                },
                status=status.HTTP_401_UNAUTHORIZED
            )

        # ---------------------------------------------
        # 2. Get payload
        # ---------------------------------------------
        payload = request.data

        logger.info("Shiprocket webhook payload: %s", payload)

        if not isinstance(payload, dict):
            return Response(
                {
                    "success": True,
                    "message": "Webhook received."
                },
                status=status.HTTP_200_OK
            )

        # ---------------------------------------------
        # 3. Merge nested `data` object, if any
        # ---------------------------------------------
        data = payload

        if isinstance(payload.get("data"), dict):
            data = {
                **payload,
                **payload["data"]
            }

        # ---------------------------------------------
        # 4. Read QNX order number
        # ---------------------------------------------
        order_reference = (
            data.get("channel_order_id")
            or data.get("channel_order_number")
            or data.get("order_number")
            or data.get("order_id")
        )

        if order_reference is not None:
            order_reference = str(order_reference).strip()

        # ---------------------------------------------
        # 5. Read Shiprocket order ID
        # ---------------------------------------------
        shiprocket_order_id = (
            data.get("sr_order_id")
            or data.get("shiprocket_order_id")
            or data.get("shipment_order_id")
        )

        if shiprocket_order_id is not None:
            shiprocket_order_id = str(shiprocket_order_id).strip()

        # ---------------------------------------------
        # 6. Read AWB number
        # ---------------------------------------------
        awb_code = (
            data.get("awb")
            or data.get("awb_code")
            or data.get("awb_number")
        )

        if awb_code is not None:
            awb_code = str(awb_code).strip()

        # ---------------------------------------------
        # 7. Read courier name
        # ---------------------------------------------
        courier_name = (
            data.get("courier_name")
            or data.get("courier_company")
            or data.get("courier")
        )

        if courier_name is not None:
            courier_name = str(courier_name).strip()

        # ---------------------------------------------
        # 8. Read current shipment status
        # ---------------------------------------------
        current_status = (
            data.get("current_status")
            or data.get("shipment_status")
            or data.get("status")
        )

        shipment_data = data.get("shipment")

        if not current_status and isinstance(shipment_data, dict):
            current_status = (
                shipment_data.get("current_status")
                or shipment_data.get("shipment_status")
                or shipment_data.get("status")
            )

        if not current_status:
            logger.warning("Shiprocket webhook received without status.")

            return Response(
                {
                    "success": True,
                    "message": "Webhook received, but shipment status is missing."
                },
                status=status.HTTP_200_OK
            )

        # ---------------------------------------------
        # 9. Normalize Shiprocket status
        # ---------------------------------------------
        shiprocket_status = (
            str(current_status)
            .strip()
            .upper()
            .replace("_", " ")
            .replace("-", " ")
        )

        # ---------------------------------------------
        # 10. Map Shiprocket status to QNX status
        # ---------------------------------------------
        status_map = {
            "NEW": "PENDING",
            "PENDING": "PENDING",

            "CONFIRMED": "CONFIRMED",
            "ORDER CONFIRMED": "CONFIRMED",
            "INVOICED": "CONFIRMED",

            "READY TO SHIP": "PACKED",
            "PACKED": "PACKED",
            "PICKUP SCHEDULED": "PACKED",
            "PICKUP GENERATED": "PACKED",
            "PICKUP QUEUED": "PACKED",

            "SHIPPED": "SHIPPED",
            "PICKED UP": "SHIPPED",
            "IN TRANSIT": "SHIPPED",
            "DISPATCHED": "SHIPPED",

            "OUT FOR DELIVERY": "OUT_FOR_DELIVERY",

            # Delivery झाल्यावर database मधील final order status
            "DELIVERED": "DELIVERED",

            "CANCELLED": "CANCELLED",
            "CANCELED": "CANCELLED",
            "ORDER CANCELLED": "CANCELLED",
            "ORDER CANCELED": "CANCELLED",

            "RETURN PENDING": "RETURN_REQUESTED",
            "RETURN REQUESTED": "RETURN_REQUESTED",
            "RETURN INITIATED": "RETURN_REQUESTED",
            "RTO INITIATED": "RETURN_REQUESTED",

            "RETURN PICKUP QUEUED": "RETURN_PICKUP",
            "RETURN PICKUP": "RETURN_PICKUP",
            "OUT FOR PICKUP": "RETURN_PICKUP",

            "RETURN IN TRANSIT": "RETURN_IN_TRANSIT",
            "RTO IN TRANSIT": "RETURN_IN_TRANSIT",

            "RETURNED": "RETURNED",
            "RETURN DELIVERED": "RETURNED",
            "RTO DELIVERED": "RETURNED",
        }

        new_status = status_map.get(shiprocket_status)

        if not new_status:
            logger.warning(
                "Unmapped Shiprocket status: %s",
                shiprocket_status
            )

            return Response(
                {
                    "success": True,
                    "message": "Webhook received; status is not mapped.",
                    "shiprocket_status": shiprocket_status
                },
                status=status.HTTP_200_OK
            )

        # ---------------------------------------------
        # 11. Find QNX order by number / SR ID / AWB
        # ---------------------------------------------
        query = Q()

        if order_reference:
            query |= Q(order_number=order_reference)

        if shiprocket_order_id:
            query |= Q(
                shipment__shiprocket_order_id=shiprocket_order_id
            )

        if awb_code:
            query |= Q(shipment__awb_code=awb_code)

        if not query:
            return Response(
                {
                    "success": True,
                    "message": "Webhook received; order reference is missing."
                },
                status=status.HTTP_200_OK
            )

        order = (
            ShipOrder.objects
            .select_for_update()
            .filter(query)
            .distinct()
            .first()
        )

        if not order:
            logger.warning(
                "ShipOrder not found | order=%s | SR ID=%s | AWB=%s",
                order_reference,
                shiprocket_order_id,
                awb_code
            )

            return Response(
                {
                    "success": True,
                    "message": "Webhook received, but matching order was not found."
                },
                status=status.HTTP_200_OK
            )

        # ---------------------------------------------
        # 12. Update order status and delivery date
        # ---------------------------------------------
        old_status = order.status
        update_fields = []

        if order.status != new_status:
            order.status = new_status
            update_fields.append("status")

        # प्रथमच DELIVERED झाल्यावरच date save होईल.
        # Duplicate webhook नंतर date बदलणार नाही.
        if new_status == "DELIVERED" and not order.delivered_date:
            order.delivered_date = timezone.now()
            update_fields.append("delivered_date")

        if courier_name and order.courier_name != courier_name:
            order.courier_name = courier_name
            update_fields.append("courier_name")

        if update_fields:
            update_fields.append("updated_at")
            order.save(update_fields=update_fields)

        if new_status == "CANCELLED":
            release_reserved_stock(order)

        logger.info(
            "Order synchronized | Order=%s | Old=%s | New=%s | Delivered Date=%s",
            order.order_number,
            old_status,
            order.status,
            order.delivered_date
        )

        return Response(
            {
                "success": True,
                "message": "Order status synchronized successfully.",
                "order_id": order.id,
                "order_number": order.order_number,
                "old_status": old_status,
                "new_status": order.status,
                "delivered_date": order.delivered_date,
                "courier_name": order.courier_name
            },
            status=status.HTTP_200_OK
        )

from django.db import transaction
from django.utils import timezone

from rest_framework.permissions import IsAdminUser
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .models import ShipOrder


class ManualOrderDeliveredAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # फक्त Django admin/staff user ही API call करू शकतो.

    @transaction.atomic

    def post(self, request):

        order_id = request.data.get("order_id")

        if not order_id:
            return Response(
                {
                    "success": False,
                    "message": "order_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            order_id = int(order_id)
        except (ValueError, TypeError):
            return Response(
                {
                    "success": False,
                    "message": "Valid order_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        order = (
            ShipOrder.objects
            .select_for_update()
            .filter(id=order_id)
            .first()
        )

        if not order:
            return Response(
                {
                    "success": False,
                    "message": "Order not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # Cancelled किंवा returned order ला manual delivered करू नका.
        restricted_statuses = [
            "CANCELLED",
            "RETURNED",
            "RETURN_IN_TRANSIT",
            "RETURN_PICKUP",
            "RETURN_REQUESTED",
        ]

        if order.status in restricted_statuses:
            return Response(
                {
                    "success": False,
                    "message": (
                        f"Order with status {order.status} "
                        "cannot be marked as delivered."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        old_status = order.status
        update_fields = []

        # Order status manually delivered करा
        if order.status != "DELIVERED":
            order.status = "DELIVERED"
            update_fields.append("status")

        # Date फक्त एकदाच save होईल
        if not order.delivered_date:
            order.delivered_date = timezone.now()
            update_fields.append("delivered_date")

        if update_fields:
            update_fields.append("updated_at")

            order.save(
                update_fields=update_fields
            )

        return Response(
            {
                "success": True,
                "message": "Order marked as delivered successfully.",
                "order_id": order.id,
                "order_number": order.order_number,
                "old_status": old_status,
                "new_status": order.status,
                "delivered_date": order.delivered_date,
            },
            status=status.HTTP_200_OK
        )
        
        
        

class CompanyReturnOrderListAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            user = request.user
            company_id = request.data.get("company_id")

            if not company_id:
                return Response({
                    "success": False,
                    "message": "company_id is required."
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                company_id = int(company_id)
                if company_id <= 0:
                    raise ValueError
            except (ValueError, TypeError):
                return Response({
                    "success": False,
                    "message": "Valid company_id is required."
                }, status=status.HTTP_400_BAD_REQUEST)

            # कंपनी अस्तित्वात आहे आणि login user चीच आहे का?
            company = Company.objects.filter(
                id=company_id,
                user=user
            ).first()

            if not company:
                return Response({
                    "success": False,
                    "message": "Company not found or you do not have access to this company."
                }, status=status.HTTP_403_FORBIDDEN)

            # फक्त निवडलेल्या कंपनीचे Return Orders
            return_orders = (
                ReturnOrder.objects
                .filter(order__company_id=company.id)
                .select_related(
                    "order",
                    "order__product",
                    "order__company",
                    "order__user"
                )
                .order_by("-created_at")
            )

            data = []

            for return_order in return_orders:
                order = return_order.order

                data.append({
                    "return_id": return_order.id,
                    "return_number": getattr(
                        return_order, "return_number", None
                    ),
                    "order_id": order.id,
                    "order_number": order.order_number,
                    "company_id": order.company_id,
                    "company_name": order.company.name,
                    "product_id": order.product_id,
                    "product": (
                        order.product.name if order.product else None
                    ),
                    "quantity": getattr(
                        return_order, "quantity", None
                    ),
                    "reason": getattr(return_order, "reason", None),
                    "reason_note": getattr(
                        return_order, "reason_note", None
                    ),
                    "refund_amount": getattr(
                        return_order, "refund_amount", None
                    ),
                    "status": getattr(return_order, "status", None),
                    "order_status": order.status,
                    "created_at": return_order.created_at,
                    "updated_at": return_order.updated_at,
                })

            return Response({
                "success": True,
                "message": "Company return orders fetched successfully.",
                "company_id": company.id,
                "company_name": company.name,
                "count": len(data),
                "data": data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({
                "success": False,
                "message": "Failed to fetch company return orders.",
                "error": str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            
            
            

from shiprocket.models import (
    PackingMaterialEnquiry,
    PackingMaterialEnquiryItem
)

from company.models import Company


class PackingMaterialEnquiryCreateAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        try:
            customer = request.user

            company_id = request.data.get("company_id")
            description = request.data.get("description", "")
            items = request.data.get("items")

            # -----------------------------------------
            # 1. Company Validation
            # -----------------------------------------

            if not company_id:
                return Response(
                    {
                        "success": False,
                        "message": "company_id is required."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                company = Company.objects.get(
                    id=company_id
                )
            except Company.DoesNotExist:
                return Response(
                    {
                        "success": False,
                        "message": "Company not found."
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # -----------------------------------------
            # 2. Items Validation
            # -----------------------------------------

            if not items:
                return Response(
                    {
                        "success": False,
                        "message": "At least one packing material is required."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not isinstance(items, list):
                return Response(
                    {
                        "success": False,
                        "message": "items must be a list."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # -----------------------------------------
            # 3. Validate All Items Before Creating
            # -----------------------------------------

            validated_items = []

            for index, item in enumerate(items, start=1):

                if not isinstance(item, dict):
                    return Response(
                        {
                            "success": False,
                            "message": f"Item {index} must be an object."
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                material_name = item.get("material_name")
                quantity = item.get("quantity")
                unit = item.get("unit")
                size = item.get("size")
                item_description = item.get("description")

                if not material_name:
                    return Response(
                        {
                            "success": False,
                            "message": f"material_name is required for item {index}."
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if quantity in [None, ""]:
                    return Response(
                        {
                            "success": False,
                            "message": f"quantity is required for item {index}."
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if unit in [None, ""]:
                    return Response(
                        {
                            "success": False,
                            "message": f"unit is required for item {index}."
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                try:
                    quantity_value = float(quantity)

                    if quantity_value <= 0:
                        raise ValueError

                except (ValueError, TypeError):
                    return Response(
                        {
                            "success": False,
                            "message": (
                                f"quantity must be greater than 0 "
                                f"for item {index}."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                validated_items.append(
                    {
                        "material_name": str(material_name).strip(),
                        "quantity": quantity_value,
                        "unit": str(unit).strip(),
                        "size": (
                            str(size).strip()
                            if size
                            else None
                        ),
                        "description": (
                            str(item_description).strip()
                            if item_description
                            else None
                        )
                    }
                )

            # -----------------------------------------
            # 4. Create Enquiry + Items
            # -----------------------------------------

            with transaction.atomic():

                enquiry = PackingMaterialEnquiry.objects.create(
                    customer=customer,
                    company=company,
                    description=description
                )

                enquiry_items = []

                for item in validated_items:

                    enquiry_items.append(
                        PackingMaterialEnquiryItem.objects.create(
                            enquiry=enquiry,
                            material_name=item["material_name"],
                            quantity=item["quantity"],
                            unit=item["unit"],
                            size=item["size"],
                            description=item["description"]
                        )
                    )

            # -----------------------------------------
            # 5. Response Items
            # -----------------------------------------

            items_data = []

            for item in enquiry_items:

                items_data.append(
                    {
                        "id": item.id,
                        "material_name": item.material_name,
                        "quantity": item.quantity,
                        "unit": item.unit,
                        "size": item.size,
                        "description": item.description
                    }
                )

            # -----------------------------------------
            # 6. Final Response
            # -----------------------------------------

            return Response(
                {
                    "success": True,
                    "message": "Packing material enquiry created successfully.",
                    "data": {
                        "enquiry_id": enquiry.id,
                        "enquiry_number": enquiry.enquiry_number,
                        "company_id": company.id,
                        "company_name": company.name,
                        "customer_id": customer.id,
                        "description": enquiry.description,
                        "status": enquiry.status,
                        "items": items_data,
                        "created_at": enquiry.created_at
                    }
                },
                status=status.HTTP_201_CREATED
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Something went wrong.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )            
            
            
class PackingMaterialEnquiryListAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminOrSupport]

    def post(self, request):

        try:

            # -----------------------------------------
            # Get All Enquiries
            # -----------------------------------------

            enquiries = (
                PackingMaterialEnquiry.objects
                .select_related("company", "customer")
                .prefetch_related("items")
                .order_by("-id")
            )

            data = []

            for enquiry in enquiries:

                # -----------------------------------------
                # Items
                # -----------------------------------------

                items_data = []

                for item in enquiry.items.all():

                    items_data.append(
                        {
                            "id": item.id,
                            "material_name": item.material_name,
                            "quantity": item.quantity,
                            "unit": item.unit,
                            "size": item.size,
                            "description": item.description
                        }
                    )

                # -----------------------------------------
                # Enquiry Data
                # -----------------------------------------

                data.append(
                    {
                        "enquiry_id": enquiry.id,

                        "enquiry_number": (
                            enquiry.enquiry_number
                        ),

                        "company_id": (
                            enquiry.company.id
                            if enquiry.company
                            else None
                        ),

                        "company_name": (
                            enquiry.company.name
                            if enquiry.company
                            else None
                        ),

                        "customer_id": (
                            enquiry.customer.id
                            if enquiry.customer
                            else None
                        ),

                        "customer_name": (
                            enquiry.customer.name
                            if enquiry.customer
                            else None
                        ),

                        "customer_email": (
                            enquiry.customer.email
                            if enquiry.customer
                            else None
                        ),

                        "customer_phone": (
                            enquiry.customer.phone_number
                            if enquiry.customer
                            else None
                        ),

                        "description": enquiry.description,

                        "status": enquiry.status,

                        "items": items_data,

                        "created_at": enquiry.created_at,

                        "updated_at": enquiry.updated_at
                    }
                )

            # -----------------------------------------
            # Final Response
            # -----------------------------------------

            return Response(
                {
                    "success": True,
                    "message": (
                        "All packing material enquiries "
                        "fetched successfully."
                    ),
                    "count": len(data),
                    "data": data
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Something went wrong.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )            






class DeliveredProductsListAPIView(APIView):
    # Shipping operations / all-orders lists: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminOrSupport]

    def post(self, request):

        try:
            # Get only DELIVERED orders
            orders = (
                ShipOrder.objects
                .filter(status="DELIVERED")
                .select_related(
                    "product",
                    "company"
                )
                .order_by("-updated_at")
            )

            products_data = []

            for order in orders:

                product = order.product
                company = order.company

                products_data.append({

                    "order_id": order.id,
                    "order_number": order.order_number,

                    "product": {
                        "product_id": product.id,
                        "product_name": product.name,
                        "thumbnail_s3_key": (
                            product.thumbnail_s3_key
                        ),
                        "product_code": product.product_code,
                    },

                    "company": {
                        "company_id": company.id,
                        "company_name": company.name,
                    },

                    "quantity": order.quantity,

                    "subtotal": order.subtotal,
                    "shipping_charge": order.shipping_charge,
                    "tax_amount": order.tax_amount,
                    "discount_amount": order.discount_amount,
                    "total_amount": order.total_amount,

                    "payment_method": order.payment_method,
                    "payment_status": order.payment_status,

                    "order_status": order.status,

                    "order_date": order.created_at,
                    "updated_at": order.updated_at,
                })

            return Response(
                {
                    "success": True,
                    "message": "Delivered products fetched successfully.",
                    "total_delivered_orders": len(products_data),
                    "data": products_data
                },
                status=status.HTTP_200_OK
            )

        except Exception:
            return Response(
                {
                    "success": False,
                    "message": "Failed to fetch delivered products."
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )



from django.db import transaction
from django.db.models import Q
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework import status

from .models import ShipOrder, ReplaceOrder


class ReplaceOrderRequestAPIView(APIView):

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):

        order_id = request.data.get("order_id")
        reason = request.data.get("reason")
        reason_note = request.data.get("reason_note", "")
        video = request.FILES.get("video")

        if not order_id or not reason:
            return Response({
                "success": False,
                "message": "order_id and reason are required."
            }, status=400)

        if reason not in dict(ReplaceOrder.REASON_CHOICES):
            return Response({
                "success": False,
                "message": "Invalid replacement reason."
            }, status=400)

        if not video:
            return Response({
                "success": False,
                "message": "Replacement product video is required."
            }, status=400)

        # Maximum 50 MB
        if video.size > 50 * 1024 * 1024:
            return Response({
                "success": False,
                "message": "Video size must not exceed 50 MB."
            }, status=400)

        if video.content_type not in (
            "video/mp4",
            "video/quicktime",
            "video/webm",
        ):
            return Response({
                "success": False,
                "message": "Only MP4, MOV and WebM videos are allowed."
            }, status=400)

        try:
            with transaction.atomic():

                order = (
                    ShipOrder.objects
                    .select_for_update()
                    .filter(
                        id=order_id,
                        user=request.user
                    )
                    .first()
                )

                if not order:
                    return Response({
                        "success": False,
                        "message": "Order not found."
                    }, status=404)

                if order.status != "DELIVERED":
                    return Response({
                        "success": False,
                        "message": "Replacement allowed only for delivered orders."
                    }, status=400)

                if order.order_type == "REPLACEMENT":
                    return Response({
                        "success": False,
                        "message": "Replacement orders cannot be replaced again."
                    }, status=400)

                if ReplaceOrder.objects.filter(
                    original_order=order
                ).exists():
                    return Response({
                        "success": False,
                        "message": "Replacement request already exists."
                    }, status=400)

                if order.return_orders.exclude(
                    status__in=["REJECTED", "CANCELLED"]
                ).exists():
                    return Response({
                        "success": False,
                        "message": "An active return request already exists."
                    }, status=400)

                # Upload video to AWS S3
                video_url = upload_video_to_s3(
                    video,
                    folder="replacement-videos"
                )

                replace_order = ReplaceOrder.objects.create(
                    original_order=order,
                    quantity=order.quantity,
                    reason=reason,
                    reason_note=reason_note,
                    video_url=video_url,
                    status="REQUESTED"
                )

            return Response({
                "success": True,
                "message": "Replacement request submitted successfully.",
                "data": {
                    "replace_id": replace_order.id,
                    "replace_number": replace_order.replace_number,
                    "original_order_number": order.order_number,
                    "quantity": replace_order.quantity,
                    "reason": replace_order.reason,
                    "video_url": replace_order.video_url,
                    "status": replace_order.status
                }
            }, status=201)

        except Exception:
            return Response({
                "success": False,
                "message": "Unable to submit replacement request."
            }, status=500)
            
            


class CompanyReplacementListAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        # ==========================================
        # 1. GET COMPANY ID
        # ==========================================

        company_id = request.data.get("company_id")

        if not company_id:
            return Response({
                "success": False,
                "message": "company_id is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            company_id = int(company_id)

            if company_id <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return Response({
                "success": False,
                "message": "Invalid company_id."
            }, status=status.HTTP_400_BAD_REQUEST)

        # ==========================================
        # 2. FETCH COMPANY REPLACEMENT REQUESTS
        # ==========================================

        replacements = (
            ReplaceOrder.objects
            .filter(
                original_order__company_id=company_id
            )
            .select_related(
                "original_order",
                "original_order__user",
                "original_order__company",
                "original_order__product",
                "original_order__address",
                "replacement_order"
            )
            .order_by("-created_at")
        )

        data = []

        # ==========================================
        # 3. BUILD RESPONSE
        # ==========================================

        for replacement in replacements:

            original_order = replacement.original_order
            replacement_order = replacement.replacement_order

            customer = original_order.user
            address = original_order.address
            product = original_order.product
            company = original_order.company

            data.append({

                "replace_id": replacement.id,
                "replace_number": replacement.replace_number,

                "replacement_status": replacement.status,

                # -------------------------------
                # COMPANY DETAILS
                # -------------------------------

                "company": {
                    "company_id": company.id,
                    "company_name": company.name
                },

                # -------------------------------
                # CUSTOMER DETAILS
                # -------------------------------

                "customer": {
                    "user_id": customer.id if customer else None,

                    "name": (
                        address.full_name
                        if address else None
                    ),

                    "email": (
                        customer.email
                        if customer else None
                    ),

                    "mobile": (
                        address.mobile_no
                        if address else None
                    )
                },

                # -------------------------------
                # PRODUCT DETAILS
                # -------------------------------

                "product": {
                    "product_id": product.id if product else None,

                    "product_name": (
                        product.name
                        if product else None
                    ),

                    "thumbnail_s3_key": (
                        product.thumbnail_s3_key
                        if product else None
                    ),

                    "quantity": replacement.quantity
                },

                # -------------------------------
                # ORIGINAL ORDER
                # -------------------------------

                "original_order": {
                    "order_id": original_order.id,
                    "order_number": original_order.order_number,
                    "order_status": original_order.status,
                    "order_quantity": original_order.quantity,
                    "payment_method": original_order.payment_method,
                    "total_amount": str(original_order.total_amount),
                    "created_at": original_order.created_at
                },

                # -------------------------------
                # REPLACEMENT REASON AND VIDEO
                # -------------------------------

                "reason": replacement.reason,
                "reason_note": replacement.reason_note,

                "video_url": replacement.video_url,

                "admin_note": replacement.admin_note,

                # -------------------------------
                # DELIVERY ADDRESS
                # -------------------------------

                "address": {
                    "address_id": address.id if address else None,
                    "full_name": address.full_name if address else None,
                    "address_line1": (
                        address.address_line1
                        if address else None
                    ),
                    "address_line2": (
                        address.address_line2
                        if address else None
                    ),
                    "city": address.city if address else None,
                    "state": address.state if address else None,
                    "pincode": address.pincode if address else None,
                    "mobile_no": address.mobile_no if address else None
                },

                # -------------------------------
                # NEW REPLACEMENT ORDER
                # -------------------------------

                "replacement_order": (
                    {
                        "order_id": replacement_order.id,
                        "order_number": replacement_order.order_number,
                        "status": replacement_order.status,
                        "order_type": replacement_order.order_type,
                        "quantity": replacement_order.quantity,
                        "payment_required": replacement_order.payment_required,
                        "created_at": replacement_order.created_at
                    }
                    if replacement_order else None
                ),

                "created_at": replacement.created_at,
                "updated_at": replacement.updated_at
            })

        # ==========================================
        # 4. FINAL RESPONSE
        # ==========================================

        return Response({
            "success": True,
            "message": "Company replacement requests fetched successfully.",
            "company_id": company_id,
            "count": len(data),
            "data": data
        }, status=status.HTTP_200_OK)

class ReplaceOrderListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):

        # Get replacement orders with related order details.
        queryset = ReplaceOrder.objects.select_related(
            "original_order",
            "original_order__product",
            "original_order__user",
            "replacement_order"
        ).order_by("-created_at")

        # Customers can access only their own replacement orders.
        if not (
            request.user.is_staff
            or request.user.is_superuser
        ):
            queryset = queryset.filter(
                original_order__user=request.user
            )

        # Filter by replacement status.
        replace_status = str(
            request.query_params.get("status") or ""
        ).strip().upper()

        if replace_status:

            valid_statuses = {
                key for key, _ in ReplaceOrder.STATUS_CHOICES
            }

            if replace_status not in valid_statuses:
                return Response({
                    "success": False,
                    "message": "Invalid replacement status.",
                    "allowed_statuses": sorted(valid_statuses)
                }, status=status.HTTP_400_BAD_REQUEST)

            queryset = queryset.filter(
                status=replace_status
            )

        # Filter by original order ID.
        order_id = request.query_params.get("order_id")

        if order_id:

            try:
                order_id = int(order_id)

                if order_id <= 0:
                    raise ValueError

            except (ValueError, TypeError):
                return Response({
                    "success": False,
                    "message": "Invalid order ID."
                }, status=status.HTTP_400_BAD_REQUEST)

            queryset = queryset.filter(
                original_order_id=order_id
            )

        # Search by replacement number.
        replace_number = str(
            request.query_params.get("replace_number") or ""
        ).strip()

        if replace_number:
            queryset = queryset.filter(
                replace_number__iexact=replace_number
            )

        # Serialize replacement order details.
        serializer = ReplaceOrderListSerializer(
            queryset,
            many=True
        )

        return Response({
            "success": True,
            "message": "Replacement orders fetched successfully.",
            "count": len(serializer.data),
            "data": serializer.data
        }, status=status.HTTP_200_OK)

class ReplaceOrderApproveAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        replace_id = request.data.get("replace_id")
        admin_note = request.data.get("admin_note", "")

        # ==========================================
        # 1. VALIDATE REQUEST
        # ==========================================

        try:
            replace_id = int(replace_id)
            if replace_id <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return Response({
                "success": False,
                "message": "Valid replace_id is required."
            }, status=400)

        if not isinstance(admin_note, str):
            return Response({
                "success": False,
                "message": "admin_note must be a string."
            }, status=400)

        # ==========================================
        # 2. APPROVE + CREATE LOCAL ORDER
        # ==========================================

        try:
            with transaction.atomic():

                replacement = (
                    ReplaceOrder.objects
                    .select_for_update()
                    .select_related(
                        "original_order__user",
                        "original_order__company",
                        "original_order__product",
                        "original_order__address"
                    )
                    .filter(id=replace_id)
                    .first()
                )

                if not replacement:
                    return Response({
                        "success": False,
                        "message": "Replacement request not found."
                    }, status=404)

                # If order already exists, never create again.
                if replacement.replacement_order_id:
                    existing_order = replacement.replacement_order

                    return Response({
                        "success": False,
                        "message": (
                            "Replacement order already created. "
                            "Use shipment recovery instead of approving again."
                        ),
                        "data": {
                            "replace_id": replacement.id,
                            "new_order_id": existing_order.id,
                            "new_order_number": existing_order.order_number
                        }
                    }, status=409)

                if replacement.status != "REQUESTED":
                    return Response({
                        "success": False,
                        "message": "Replacement already processed.",
                        "replacement_status": replacement.status
                    }, status=400)

                original = replacement.original_order

                if original.status != "DELIVERED":
                    return Response({
                        "success": False,
                        "message": "Only DELIVERED orders can be replaced."
                    }, status=400)

                if original.order_type == "REPLACEMENT":
                    return Response({
                        "success": False,
                        "message": "Replacement orders cannot be replaced again."
                    }, status=400)

                if not original.user_id:
                    return Response({
                        "success": False,
                        "message": "Original order customer not found."
                    }, status=400)

                quantity = replacement.quantity

                if quantity <= 0 or quantity > original.quantity:
                    return Response({
                        "success": False,
                        "message": "Invalid replacement quantity."
                    }, status=400)

                user = original.user
                company = original.company
                product = original.product
                address = original.address

                if not company.pincode:
                    return Response({
                        "success": False,
                        "message": "Company pickup pincode missing."
                    }, status=400)

                if not company.pickup_location:
                    return Response({
                        "success": False,
                        "message": "Company pickup location missing."
                    }, status=400)

                if not address.pincode:
                    return Response({
                        "success": False,
                        "message": "Delivery pincode missing."
                    }, status=400)

                # ==========================================
                # 3. ORIGINAL PRICE + DIMENSIONS
                # ==========================================

                original_item = (
                    ShipOrderItem.objects
                    .filter(
                        order=original,
                        product=product
                    )
                    .first()
                )

                if original_item:
                    price = original_item.price
                else:
                    price = (
                        original.subtotal / original.quantity
                    )

                subtotal = (
                    price * quantity
                ).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP
                )

                def dimension(value):
                    return float(str(value or 0).split()[0])

                try:
                    weight = dimension(product.weight)
                    length = dimension(product.length)
                    breadth = dimension(product.width)
                    height = dimension(product.height)

                    if min(weight, length, breadth, height) <= 0:
                        raise ValueError("Invalid dimensions")

                except (ValueError, TypeError, IndexError):
                    return Response({
                        "success": False,
                        "message": "Invalid product dimensions or weight."
                    }, status=400)

                order_number = (
                    f"QNX-REP-{uuid.uuid4().hex[:12].upper()}"
                )

                new_order = ShipOrder.objects.create(
                    order_number=order_number,
                    user=user,
                    company=company,
                    product=product,
                    address=address,
                    quantity=quantity,

                    # No COD collection for replacement
                    payment_method="PREPAID",
                    payment_status=True,
                    payment_required=False,
                    order_type="REPLACEMENT",

                    subtotal=subtotal,
                    shipping_charge=Decimal("0.00"),
                    tax_amount=Decimal("0.00"),
                    discount_amount=Decimal("0.00"),
                    total_amount=Decimal("0.00"),

                    status="PENDING",
                    source=original.source,

                    notes=(
                        f"Replacement for {original.order_number}. "
                        f"Request: {replacement.replace_number}"
                    )
                )

                ShipOrderItem.objects.create(
                    order=new_order,
                    product=product,
                    quantity=quantity,
                    price=price,
                    total=subtotal
                )

                replacement.replacement_order = new_order
                replacement.status = "APPROVED"
                replacement.admin_note = admin_note
                replacement.save(update_fields=[
                    "replacement_order",
                    "status",
                    "admin_note",
                    "updated_at"
                ])

        except Exception:
            logger.exception(
                "Replacement local order creation failed: %s",
                replace_id
            )
            return Response({
                "success": False,
                "message": "Unable to approve replacement."
            }, status=500)

        # ==========================================
        # 4. CHECK SHIPROCKET SERVICEABILITY
        # ==========================================

        try:
            shipping_response = ShiprocketService.check_serviceability(
                pickup_pincode=company.pincode,
                delivery_pincode=address.pincode,
                weight=weight,
                length=length,
                breadth=breadth,
                height=height,
                cod=False
            )

            available_couriers = (
                shipping_response.get("data") or {}
            ).get("available_courier_companies") or []

            if not available_couriers:
                return Response({
                    "success": False,
                    "message": (
                        "Replacement approved and local order created, "
                        "but no courier is available."
                    ),
                    "order_id": new_order.id,
                    "order_number": new_order.order_number,
                    "stage": "SERVICEABILITY_FAILED"
                }, status=502)

            courier = available_couriers[0]
            courier_id = courier.get("courier_company_id")
            courier_name = courier.get("courier_name")

            if not courier_id:
                return Response({
                    "success": False,
                    "message": "Courier ID not available.",
                    "order_id": new_order.id,
                    "stage": "SERVICEABILITY_FAILED"
                }, status=502)

            freight_charge = Decimal(
                str(courier.get("freight_charge") or 0)
            )

            new_order.courier_id = courier_id
            new_order.courier_name = courier_name
            new_order.save(update_fields=[
                "courier_id",
                "courier_name",
                "updated_at"
            ])

        except Exception:
            logger.exception(
                "Replacement serviceability failed: %s",
                new_order.order_number
            )
            return Response({
                "success": False,
                "message": "Replacement created but serviceability failed.",
                "order_id": new_order.id,
                "stage": "SERVICEABILITY_FAILED"
            }, status=502)

        # ==========================================
        # 5. CREATE SHIPROCKET ORDER
        # ==========================================

        payload = {
            "order_id": new_order.order_number,
            "order_date": timezone.localtime(
                new_order.created_at
            ).strftime("%Y-%m-%d %H:%M"),

            "pickup_location": company.pickup_location,

            "billing_customer_name": address.full_name,
            "billing_last_name": "",
            "billing_address": address.address_line1,
            "billing_address_2": address.address_line2 or "",
            "billing_city": address.city,
            "billing_pincode": address.pincode,
            "billing_state": address.state,
            "billing_country": "India",
            "billing_email": user.email or "",
            "billing_phone": address.mobile_no,

            "shipping_is_billing": True,

            "order_items": [{
                "name": product.name,
                "sku": product.product_code or str(product.id),
                "units": quantity,
                "selling_price": str(price)
            }],

            # Shiprocket must not collect COD
            "payment_method": "PREPAID",

            # Product value for shipment documentation
            "sub_total": str(subtotal),

            "length": length,
            "breadth": breadth,
            "height": height,
            "weight": weight
        }

        try:
            shiprocket_response = ShiprocketService.create_order(
                payload
            )

        except Exception:
            logger.exception(
                "Replacement Shiprocket order creation failed: %s",
                new_order.order_number
            )
            return Response({
                "success": False,
                "message": (
                    "Replacement order created locally, but "
                    "Shiprocket creation failed. Verify remotely "
                    "before retrying."
                ),
                "order_id": new_order.id,
                "order_number": new_order.order_number,
                "stage": "SHIPROCKET_CREATE_FAILED"
            }, status=502)

        if (
            str(shiprocket_response.get("status_code")) != "1"
            or not shiprocket_response.get("shipment_id")
        ):
            return Response({
                "success": False,
                "message": "Shiprocket order creation not confirmed.",
                "order_id": new_order.id,
                "order_number": new_order.order_number,
                "stage": "SHIPROCKET_CREATE_FAILED",
                "shiprocket_response": shiprocket_response
            }, status=502)

        # ==========================================
        # 6. SAVE SHIPMENT
        # ==========================================

        try:
            shipment, _ = Shipment.objects.get_or_create(
                order=new_order
            )

            shipment.shiprocket_order_id = str(
                shiprocket_response.get("order_id") or ""
            )
            shipment.shipment_id = str(
                shiprocket_response["shipment_id"]
            )
            shipment.awb_code = (
                shiprocket_response.get("awb_code") or ""
            )
            shipment.courier_company = courier_name or ""
            shipment.shipping_charge = freight_charge
            shipment.status = "NEW"
            shipment.save()

            new_order.status = "CONFIRMED"
            new_order.save(update_fields=[
                "status",
                "updated_at"
            ])

        except Exception:
            logger.exception(
                "Replacement shipment save failed: %s",
                new_order.order_number
            )
            return Response({
                "success": False,
                "message": (
                    "Shiprocket shipment created but local saving failed. "
                    "Reconcile before retrying."
                ),
                "order_id": new_order.id,
                "stage": "SHIPMENT_SAVE_FAILED"
            }, status=500)

        # ==========================================
        # 7. AUTOMATIC AWB ASSIGNMENT
        # ==========================================

        try:
            awb_response = ShiprocketService.assign_awb(
                shipment_id=shipment.shipment_id,
                courier_company_id=new_order.courier_id
            )

        except Exception:
            logger.exception(
                "Replacement AWB assignment failed: %s",
                shipment.shipment_id
            )
            return Response({
                "success": False,
                "message": (
                    "Replacement shipment created, "
                    "but AWB assignment failed."
                ),
                "order_id": new_order.id,
                "order_number": new_order.order_number,
                "shipment_id": shipment.shipment_id,
                "stage": "AWB_ASSIGN_FAILED",
                "retry_required": True
            }, status=502)

        # ==========================================
        # 8. VALIDATE AWB RESPONSE
        # ==========================================

        if str(awb_response.get("awb_assign_status")) != "1":
            return Response({
                "success": False,
                "message": "AWB was not assigned.",
                "order_id": new_order.id,
                "shipment_id": shipment.shipment_id,
                "stage": "AWB_ASSIGN_FAILED",
                "retry_required": True,
                "awb_response": awb_response
            }, status=502)

        awb_data = awb_response.get("response") or {}

        if isinstance(awb_data, dict):
            awb_data = awb_data.get("data", awb_data)

        if not isinstance(awb_data, dict):
            awb_data = {}

        awb_code = awb_data.get("awb_code")

        if not awb_code:
            return Response({
                "success": False,
                "message": "AWB response needs verification.",
                "order_id": new_order.id,
                "shipment_id": shipment.shipment_id,
                "stage": "AWB_VERIFICATION_REQUIRED",
                "retry_required": False
            }, status=502)

        # ==========================================
        # 9. SAVE AWB DETAILS
        # ==========================================

        try:
            with transaction.atomic():

                shipment.awb_code = str(awb_code)
                shipment.courier_company = (
                    awb_data.get("courier_name")
                    or new_order.courier_name
                    or ""
                )
                shipment.status = "AWB_ASSIGNED"

                freight = awb_data.get("freight_charges")
                if freight is not None:
                    shipment.shipping_charge = Decimal(
                        str(freight)
                    )

                shipment.save()

                assigned_courier_id = awb_data.get(
                    "courier_company_id"
                )

                if assigned_courier_id:
                    new_order.courier_id = assigned_courier_id

                new_order.courier_name = (
                    shipment.courier_company
                )

                new_order.save(update_fields=[
                    "courier_id",
                    "courier_name",
                    "updated_at"
                ])

        except Exception:
            logger.exception(
                "Replacement AWB saving failed: %s",
                new_order.order_number
            )
            return Response({
                "success": False,
                "message": (
                    "AWB assigned remotely but local saving failed. "
                    "Reconcile before retrying."
                ),
                "order_id": new_order.id,
                "shipment_id": shipment.shipment_id,
                "awb_code": str(awb_code),
                "stage": "AWB_SAVE_FAILED"
            }, status=500)

        # ==========================================
        # 10. FINAL SUCCESS RESPONSE
        # ==========================================

        return Response({
            "success": True,
            "message": (
                "Replacement approved, new order created "
                "and AWB assigned successfully."
            ),
            "data": {
                "replace_id": replacement.id,
                "replace_number": replacement.replace_number,
                "replacement_status": replacement.status,

                "original_order_id": original.id,
                "original_order_number": original.order_number,

                "new_order_id": new_order.id,
                "new_order_number": new_order.order_number,

                "user_id": new_order.user_id,
                "company_id": new_order.company_id,
                "product_id": new_order.product_id,
                "address_id": new_order.address_id,

                "quantity": new_order.quantity,
                "order_type": new_order.order_type,
                "payment_method": new_order.payment_method,
                "payment_required": new_order.payment_required,
                "total_amount": str(new_order.total_amount),
                "order_status": new_order.status,

                "shipment": {
                    "shiprocket_order_id": shipment.shiprocket_order_id,
                    "shipment_id": shipment.shipment_id,
                    "awb_code": shipment.awb_code,
                    "courier_company": shipment.courier_company,
                    "shipping_charge": str(shipment.shipping_charge),
                    "status": shipment.status
                }
            }
        }, status=201)
