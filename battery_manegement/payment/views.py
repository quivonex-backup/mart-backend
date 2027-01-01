from decimal import Decimal
import logging
from django.core.mail import message
import razorpay
from django.utils import timezone
from datetime import timedelta
from django.conf import settings
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
import urllib
from .models import CustomerSubscription, CustomerSubscriptionPlan, PaymentSetting, PropertySubscriptionPlan, PropertySubscriptionPayment, CustomerSubscriptionPayment
from real_estate.models import Property
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication
from admin_profile.permissions import IsPlatformAdmin
from rest_framework.permissions import IsAuthenticated
from .whatsapp import send_property_subscription_success_message, send_customer_subscription_success_message, send_bazaar_communication_subscription_message
# Models
from shiprocket.models import (ShipOrder,ShipOrderItem,Shipment,ShipCheckout,)
from state.services.shiprocket import ShiprocketService
from state.services.shipping_package import calculate_package_dimensions

client = razorpay.Client(
    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
)

from decimal import Decimal, InvalidOperation
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import PaymentSetting


class CreatePaymentSettingAPIView(APIView):

    # Changes what buyers/companies pay: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        payment_type = request.data.get(
            "payment_type"
        )

        amount = request.data.get(
            "amount"
        )

        # =========================================
        # VALIDATION
        # =========================================

        if not payment_type or amount is None:

            return Response(
                {
                    "status": False,
                    "message": (
                        "payment_type and amount "
                        "are required"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =========================================
        # AMOUNT VALIDATION
        # =========================================

        try:

            amount = Decimal(
                str(amount)
            )

        except (InvalidOperation, ValueError):

            return Response(
                {
                    "status": False,
                    "message": "Invalid amount"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if amount <= 0:

            return Response(
                {
                    "status": False,
                    "message": (
                        "Amount must be greater than 0"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =========================================
        # DUPLICATE CHECK
        # =========================================

        if PaymentSetting.objects.filter(
            payment_type=payment_type
        ).exists():

            return Response(
                {
                    "status": False,
                    "message": (
                        "Payment setting already exists"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =========================================
        # CREATE
        # =========================================

        payment_setting = (
            PaymentSetting.objects.create(

                payment_type=payment_type,

                amount=amount

            )
        )

        return Response(
            {
                "status": True,

                "message": (
                    "Payment setting created successfully"
                ),

                "data": {

                    "id": payment_setting.id,

                    "payment_type": (
                        payment_setting.payment_type
                    ),

                    "amount": str(
                        payment_setting.amount
                    ),

                    "is_active": (
                        payment_setting.is_active
                    )

                }
            },
            status=status.HTTP_201_CREATED
        )

class UpdateCompanyRegistrationAmountAPIView(APIView):

    # Changes what buyers/companies pay: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):

        amount = request.data.get("amount")

        # =========================================
        # VALIDATION
        # =========================================

        if amount is None:

            return Response(
                {
                    "status": False,
                    "message": "Amount is required"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            amount = Decimal(
                str(amount)
            )

        except (InvalidOperation, ValueError):

            return Response(
                {
                    "status": False,
                    "message": "Invalid amount"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if amount <= 0:

            return Response(
                {
                    "status": False,
                    "message": (
                        "Amount must be greater than 0"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =========================================
        # GET OR CREATE AMOUNT
        # =========================================

        payment_amount = (
            PaymentSetting.objects
            .first()
        )

        if not payment_amount:

            payment_amount = (
                PaymentSetting.objects.create(
                    payment_type=PaymentSetting.COMPANY_REGISTRATION,
                    amount=amount
                )
            )

        else:

            payment_amount.amount = amount

            payment_amount.save(
                update_fields=[
                    "amount",
                    "updated_at"
                ]
            )

        # =========================================
        # RESPONSE
        # =========================================

        return Response(
            {
                "status": True,
                "message": (
                    "Company registration amount "
                    "updated successfully"
                ),
                "data": {
                    "id": payment_amount.id,
                    "amount": str(
                        payment_amount.amount
                    )
                }
            },
            status=status.HTTP_200_OK
        )









import razorpay

from django.conf import settings
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from shiprocket.models import ShipOrder
from payment.models import RazorpayPayment


class CreateRazorpayOrderAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request):

        checkout_id = request.data.get("checkout_id")
        ship_order_id = request.data.get("ship_order_id")

        if checkout_id:
            try:
                checkout = ShipCheckout.objects.prefetch_related("orders").get(
                    id=checkout_id, user=request.user, payment_method="PREPAID"
                )
            except ShipCheckout.DoesNotExist:
                return Response({"success": False, "message": "Prepaid checkout not found."}, status=status.HTTP_404_NOT_FOUND)
            ship_order = checkout.orders.order_by("id").first()
            if ship_order is None:
                return Response({"success": False, "message": "Checkout has no orders."}, status=status.HTTP_400_BAD_REQUEST)
            if not checkout.payment_status and not checkout.orders.exclude(status="CANCELLED").exists():
                return Response(
                    {"success": False, "message": "This checkout has expired or was cancelled. Please place the order again."},
                    status=status.HTTP_409_CONFLICT,
                )
            amount = checkout.total_amount
            try:
                payment = checkout.razorpay_payment
            except RazorpayPayment.DoesNotExist:
                payment = None
        else:
            checkout = None
            if not ship_order_id:
                return Response({"success": False, "message": "checkout_id or ship_order_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        if not checkout and not ship_order_id:
            return Response({
                "success": False,
                "message": "ship_order_id is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not checkout:
            try:
                ship_order = ShipOrder.objects.get(id=ship_order_id, user=request.user)
            except ShipOrder.DoesNotExist:
                return Response({"success": False, "message": "ShipOrder not found."}, status=status.HTTP_404_NOT_FOUND)

        # Check existing Razorpay payment
        if not checkout:
            try:
                payment = ship_order.razorpay_payment
            except RazorpayPayment.DoesNotExist:
                payment = None

        # Already successful
        if payment and payment.status == "success":
            return Response({
                "success": False,
                "message": "Payment already completed.",
                "data": {
                    "ship_order_id": ship_order.id,
                    "razorpay_order_id": payment.razorpay_order_id,
                    "status": payment.status
                }
            }, status=status.HTTP_400_BAD_REQUEST)

        # Amount
        if not checkout:
            amount = ship_order.total_amount

        if not amount or amount <= 0:
            return Response({
                "success": False,
                "message": "Invalid order amount."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Razorpay client
        client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            )
        )

        # Amount in paise
        amount_in_paise = int(
            float(amount) * 100
        )

        # Create Razorpay order
        razorpay_order = client.order.create({
            "amount": amount_in_paise,
            "currency": "INR",
            "receipt": str(checkout.checkout_number if checkout else ship_order.order_number),
            "notes": {
                "ship_order_id": str(ship_order.id),
                "order_number": str(ship_order.order_number),
                **({"checkout_id": str(checkout.id), "checkout_number": checkout.checkout_number} if checkout else {}),
            }
        })

        # Create / update local payment record
        if payment:

            payment.checkout = checkout
            payment.razorpay_order_id = razorpay_order["id"]
            payment.amount = amount
            payment.currency = "INR"
            payment.status = "created"
            payment.error_code = None
            payment.error_description = None
            payment.save()

        else:

            payment = RazorpayPayment.objects.create(
                order=ship_order,
                checkout=checkout,
                razorpay_order_id=razorpay_order["id"],
                amount=amount,
                currency="INR",
                status="created"
            )

        return Response({
            "success": True,
            "message": "Razorpay Order Created Successfully.",
            "data": {
                "ship_order_id": ship_order.id,
                "order_number": ship_order.order_number,
                "checkout_id": checkout.id if checkout else None,

                "razorpay_order_id": razorpay_order["id"],

                "amount": amount_in_paise,

                "amount_rupees": float(amount),

                "currency": "INR",

                "key_id": settings.RAZORPAY_KEY_ID,

                "status": payment.status
            }
        }, status=status.HTTP_201_CREATED)


# class VerifyRazorpayPaymentAPIView(APIView):

#     permission_classes = [IsAuthenticated]

#     def post(self, request):

#         ship_order_id = request.data.get("ship_order_id")
#         razorpay_order_id = request.data.get("razorpay_order_id")
#         razorpay_payment_id = request.data.get("razorpay_payment_id")
#         razorpay_signature = request.data.get("razorpay_signature")

#         # Required fields
#         if not all([
#             ship_order_id,
#             razorpay_order_id,
#             razorpay_payment_id,
#             razorpay_signature
#         ]):
#             return Response({
#                 "success": False,
#                 "message": "ship_order_id, razorpay_order_id, "
#                            "razorpay_payment_id and razorpay_signature are required."
#             }, status=status.HTTP_400_BAD_REQUEST)

#         # Get ShipOrder
#         try:
#             ship_order = ShipOrder.objects.get(
#                 id=ship_order_id
#             )
#         except ShipOrder.DoesNotExist:
#             return Response({
#                 "success": False,
#                 "message": "ShipOrder not found."
#             }, status=status.HTTP_404_NOT_FOUND)

#         # Get Razorpay payment record
#         try:
#             payment = RazorpayPayment.objects.get(
#                 order=ship_order
#             )
#         except RazorpayPayment.DoesNotExist:
#             return Response({
#                 "success": False,
#                 "message": "Razorpay payment record not found."
#             }, status=status.HTTP_404_NOT_FOUND)

#         # Check Razorpay Order ID
#         if payment.razorpay_order_id != razorpay_order_id:
#             return Response({
#                 "success": False,
#                 "message": "Invalid Razorpay Order ID."
#             }, status=status.HTTP_400_BAD_REQUEST)

#         # Razorpay client
#         client = razorpay.Client(
#             auth=(
#                 settings.RAZORPAY_KEY_ID,
#                 settings.RAZORPAY_KEY_SECRET
#             )
#         )

#         # Verify signature
#         try:

#             client.utility.verify_payment_signature({
#                 "razorpay_order_id": razorpay_order_id,
#                 "razorpay_payment_id": razorpay_payment_id,
#                 "razorpay_signature": razorpay_signature
#             })

#         except razorpay.errors.SignatureVerificationError:

#             payment.status = "failed"
#             payment.error_code = "SIGNATURE_VERIFICATION_FAILED"
#             payment.error_description = "Razorpay signature verification failed."
#             payment.save()

#             return Response({
#                 "success": False,
#                 "message": "Payment verification failed."
#             }, status=status.HTTP_400_BAD_REQUEST)

#         # Payment successful
#         payment.razorpay_payment_id = razorpay_payment_id
#         payment.razorpay_signature = razorpay_signature
#         payment.status = "success"

#         # Get actual payment method from Razorpay
#         try:
#             payment_details = client.payment.fetch(
#                 razorpay_payment_id
#             )

#             payment.payment_method = payment_details.get(
#                 "method"
#             )

#         except Exception:
#             pass

#         payment.save()

#         return Response({
#             "success": True,
#             "message": "Payment Verified Successfully.",
#             "data": {
#                 "ship_order_id": ship_order.id,
#                 "order_number": ship_order.order_number,
#                 "razorpay_order_id": payment.razorpay_order_id,
#                 "razorpay_payment_id": payment.razorpay_payment_id,
#                 "amount": float(payment.amount),
#                 "currency": payment.currency,
#                 "payment_method": payment.payment_method,
#                 "status": payment.status
#             }
#         }, status=status.HTTP_200_OK)
# Logger
logger = logging.getLogger(__name__)

def create_shiprocket_for_paid_order(ship_order, require_payment=True):
    """
    Create or reconcile a Shiprocket shipment for a company order.

    Payment is required by default. The checkout preflight may explicitly
    disable that guard before creating a Razorpay order.

    Uses database locking to prevent concurrent duplicate
    Shiprocket creation through this application.
    """

    with transaction.atomic():

        order = (
            ShipOrder.objects
            .select_for_update()
            .select_related(
                "user", "company", "product", "address"
            )
            .get(pk=ship_order.pk)
        )

        if require_payment and order.payment_method == "PREPAID" and not order.payment_status:
            raise ValueError("Payment not completed.")
        if require_payment and not order.admin_confirmed:
            raise ValueError("Order is awaiting admin confirmation.")

        shipment = (
            Shipment.objects
            .filter(order=order)
            .first()
        )
        retry_cancelled_shipment = False

        # A prior unpaid preflight may have cancelled its reservation after a
        # sibling company order failed. Reset this local row so retry can
        # create a fresh Shiprocket order for the same child order.
        if shipment and shipment.status == "ORDER_CANCELLED" and not order.payment_status:
            shipment.shiprocket_order_id = None
            shipment.shipment_id = None
            shipment.awb_code = ""
            shipment.courier_company = ""
            shipment.tracking_url = ""
            shipment.label_url = ""
            shipment.pickup_request_id = ""
            shipment.pickup_status = "Pending"
            shipment.tracking_data = None
            shipment.status = "Pending"
            shipment.save()
            order.status = "PENDING"
            order.save(update_fields=["status", "updated_at"])
            retry_cancelled_shipment = True

        # Existing Shiprocket order must never be recreated.
        if shipment and shipment.shipment_id:

            if shipment.awb_code:
                return {
                    "success": True,
                    "message": "Shipment already created.",
                    "shipment_id": shipment.shipment_id,
                    "awb_code": shipment.awb_code,
                    "already_created": True,
                }

            # If shipment exists without AWB, retry AWB only.
        else:

            # A previous incomplete attempt may require
            # reconciliation before another external call.
            if shipment and not retry_cancelled_shipment:
                raise ValueError(
                    "Incomplete shipment record. "
                    "Reconcile with Shiprocket first."
                )

            product = order.product
            address = order.address
            company = order.company

            order_items = []

            # Use stored checkout prices, not current prices.
            saved_items = list(
                ShipOrderItem.objects.filter(order=order).select_related("product")
            )
            package = calculate_package_dimensions(
                (item.product, item.quantity) for item in saved_items
            )

            for item in saved_items:

                order_items.append({
                    "name": item.product.name,
                    "sku": (
                        item.product.product_code
                        or str(item.product.id)
                    ),
                    "units": item.quantity,
                    "selling_price": str(item.price),
                })

            if not order_items:
                raise ValueError("Order items not found.")
            if min(package.values()) <= 0:
                raise ValueError("Invalid item package dimensions or weight.")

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
                "billing_email": order.user.email or "",
                "billing_phone": address.mobile_no,

                "shipping_is_billing": True,

                "order_items": order_items,

                "payment_method": "COD" if order.payment_method == "COD" else "PREPAID",
                "sub_total": str(order.subtotal),

                "length": package["length"],
                "breadth": package["breadth"],
                "height": package["height"],
                "weight": package["weight"],
            }
            if order.payment_method == "COD":
                payload["cod_amount"] = str(order.total_amount)

            # Note: Shiprocket order creation is an external
            # side effect. An ambiguous API timeout must be
            # reconciled, not blindly retried.
            response = ShiprocketService.create_order(payload)

            if (
                str(response.get("status_code")) != "1"
                or not response.get("shipment_id")
            ):
                raise ValueError(
                    "Shiprocket creation not confirmed. "
                    "Reconcile order before retrying."
                )

            if shipment:
                shipment.shiprocket_order_id = str(response.get("order_id") or "")
                shipment.shipment_id = str(response["shipment_id"])
                shipment.awb_code = response.get("awb_code") or ""
                shipment.courier_company = order.courier_name or ""
                shipment.shipping_charge = order.shipping_charge
                shipment.status = "NEW"
                shipment.save()
            else:
                shipment = Shipment.objects.create(
                    order=order,
                    shiprocket_order_id=str(
                        response.get("order_id") or ""
                    ),
                    shipment_id=str(response["shipment_id"]),
                    awb_code=response.get("awb_code") or "",
                    courier_company=order.courier_name or "",
                    shipping_charge=order.shipping_charge,
                    status="NEW",
                )

            order.status = "CONFIRMED"
            order.save(
                update_fields=["status", "updated_at"]
            )

        # Already has AWB
        if shipment.awb_code:
            return {
                "success": True,
                "message": "Shipment already has AWB.",
                "shipment_id": shipment.shipment_id,
                "awb_code": shipment.awb_code,
                "already_created": True,
            }

        # Assign AWB to the existing shipment.
        awb_response = ShiprocketService.assign_awb(
            shipment_id=shipment.shipment_id,
            courier_company_id=order.courier_id,
        )

        if str(
            awb_response.get("awb_assign_status")
        ) != "1":
            awb_error_data = awb_response.get("response") or {}
            if isinstance(awb_error_data, dict):
                awb_error_data = awb_error_data.get("data", awb_error_data)
            if not isinstance(awb_error_data, dict):
                awb_error_data = {}
            return {
                "success": False,
                "message": "AWB assignment not confirmed.",
                "reason": awb_error_data.get("awb_assign_error") or awb_response.get("message"),
                "shipment_id": shipment.shipment_id,
                "awb_code": "",
                "stage": "AWB_ASSIGN_FAILED",
                "shiprocket_response": awb_response,
            }

        awb_data = awb_response.get("response") or {}

        if isinstance(awb_data, dict):
            awb_data = awb_data.get("data", awb_data)

        if not isinstance(awb_data, dict):
            awb_data = {}

        awb_code = awb_data.get("awb_code")

        if not awb_code:
            return {
                "success": False,
                "message": "AWB verification required.",
                "shipment_id": shipment.shipment_id,
                "awb_code": "",
                "stage": "AWB_VERIFICATION_REQUIRED",
            }

        shipment.awb_code = str(awb_code)
        shipment.status = "AWB_ASSIGNED"
        shipment.courier_company = (
            awb_data.get("courier_name")
            or order.courier_name
            or ""
        )

        freight = awb_data.get("freight_charges")

        if freight is not None:
            shipment.shipping_charge = Decimal(str(freight))

        shipment.save()

        assigned_courier_id = awb_data.get(
            "courier_company_id"
        )

        if assigned_courier_id:
            order.courier_id = assigned_courier_id

        if shipment.courier_company:
            order.courier_name = shipment.courier_company

        order.save(
            update_fields=[
                "courier_id",
                "courier_name",
                "updated_at",
            ]
        )

        return {
            "success": True,
            "message": "Shiprocket order and AWB created.",
            "shipment_id": shipment.shipment_id,
            "awb_code": shipment.awb_code,
            "already_created": False,
        }

class VerifyRazorpayPaymentAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request):

        checkout_id = request.data.get("checkout_id")
        ship_order_id = request.data.get("ship_order_id")
        razorpay_order_id = request.data.get("razorpay_order_id")
        razorpay_payment_id = request.data.get("razorpay_payment_id")
        razorpay_signature = request.data.get("razorpay_signature")

        if not all([
            (checkout_id or ship_order_id),
            razorpay_order_id,
            razorpay_payment_id,
            razorpay_signature
        ]):
            return Response({
                "success": False,
                "message": "All payment fields are required."
            }, status=status.HTTP_400_BAD_REQUEST)

        checkout = None
        if checkout_id:
            try:
                checkout = ShipCheckout.objects.get(id=checkout_id, user=request.user, payment_method="PREPAID")
                ship_order = checkout.orders.order_by("id").first()
                if not ship_order:
                    raise ShipOrder.DoesNotExist
            except (ShipCheckout.DoesNotExist, ShipOrder.DoesNotExist):
                return Response({"success": False, "message": "Checkout not found."}, status=status.HTTP_404_NOT_FOUND)
        else:
            try:
                ship_order = ShipOrder.objects.get(id=ship_order_id, user=request.user)
            except ShipOrder.DoesNotExist:
                return Response({"success": False, "message": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
            checkout = ship_order.checkout

        if ship_order.payment_method != "PREPAID":
            return Response({
                "success": False,
                "message": "This order is not PREPAID."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            payment = (RazorpayPayment.objects.get(checkout=checkout)
                       if checkout else RazorpayPayment.objects.get(order=ship_order))
        except RazorpayPayment.DoesNotExist:
            return Response({
                "success": False,
                "message": "Payment record not found."
            }, status=status.HTTP_404_NOT_FOUND)

        if payment.razorpay_order_id != razorpay_order_id:
            return Response({
                "success": False,
                "message": "Invalid Razorpay order ID."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Do not allow a different payment to replace
        # an already successful payment.
        if (
            payment.status == "success"
            and payment.razorpay_payment_id
            and payment.razorpay_payment_id != razorpay_payment_id
        ):
            return Response({
                "success": False,
                "message": "Another payment is already verified."
            }, status=status.HTTP_409_CONFLICT)

        client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            )
        )

        # STEP 1: Verify signature
        try:
            client.utility.verify_payment_signature({
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            })
        except razorpay.errors.SignatureVerificationError:
            return Response({
                "success": False,
                "message": "Invalid payment signature."
            }, status=status.HTTP_400_BAD_REQUEST)

        # STEP 2: Fetch actual payment from Razorpay
        try:
            details = client.payment.fetch(
                razorpay_payment_id
            )
        except Exception:
            logger.exception("Razorpay payment fetch failed")
            return Response({
                "success": False,
                "message": "Unable to confirm payment."
            }, status=status.HTTP_502_BAD_GATEWAY)

        # STEP 3: Confirm captured payment
        if details.get("status") != "captured":
            return Response({
                "success": False,
                "message": "Payment is not captured yet."
            }, status=status.HTTP_400_BAD_REQUEST)

        if details.get("order_id") != razorpay_order_id:
            return Response({
                "success": False,
                "message": "Razorpay payment order mismatch."
            }, status=status.HTTP_400_BAD_REQUEST)

        if details.get("currency") != "INR":
            return Response({
                "success": False,
                "message": "Invalid payment currency."
            }, status=status.HTTP_400_BAD_REQUEST)

        from decimal import Decimal, ROUND_HALF_UP

        expected_amount = int(
            (
                Decimal(str(payment.amount))
                * Decimal("100")
            ).quantize(
                Decimal("1"),
                rounding=ROUND_HALF_UP
            )
        )

        if int(details.get("amount") or 0) != expected_amount:
            return Response({
                "success": False,
                "message": "Payment amount mismatch."
            }, status=status.HTTP_400_BAD_REQUEST)

        # STEP 4: Save successful payment
        with transaction.atomic():

            locked_order = ShipOrder.objects.select_for_update().get(pk=ship_order.pk)

            locked_payment = RazorpayPayment.objects.select_for_update().get(
                pk=payment.pk
            )

            if (
                locked_payment.status == "success"
                and locked_payment.razorpay_payment_id
                and locked_payment.razorpay_payment_id != razorpay_payment_id
            ):
                return Response({
                    "success": False,
                    "message": "Different payment already verified."
                }, status=status.HTTP_409_CONFLICT)

            locked_payment.razorpay_payment_id = razorpay_payment_id
            locked_payment.razorpay_signature = razorpay_signature
            locked_payment.status = "success"
            locked_payment.payment_method = (
                details.get("method") or ""
            )
            locked_payment.error_code = None
            locked_payment.error_description = None
            locked_payment.save()

            if checkout:
                locked_checkout = ShipCheckout.objects.select_for_update().get(pk=checkout.pk)
                locked_checkout.payment_status = True
                locked_checkout.save(update_fields=["payment_status"])
                checkout.orders.select_for_update().update(payment_status=True)
            else:
                locked_order.payment_status = True
                locked_order.save(update_fields=["payment_status", "updated_at"])

        # Shipment creation is a separate admin-confirmation step, unless
        # SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT is on (PREPAID only).
        try:
            orders_to_ship = list(checkout.orders.all()) if checkout else [ship_order]
            from shiprocket.auto_create import auto_create_after_payment
            auto_created = set(auto_create_after_payment([c.id for c in orders_to_ship]))
            shipping_results = [{
                "order_number": child.order_number,
                "success": child.id in auto_created,
                "stage": (
                    "SHIPROCKET_ORDER_CREATED" if child.id in auto_created
                    else "AWAITING_ADMIN_CONFIRMATION"
                ),
                "message": (
                    "Payment verified. Shiprocket order created; courier (AWB) assignment pending."
                    if child.id in auto_created
                    else "Payment verified. Awaiting admin order confirmation before Shiprocket processing."
                ),
            } for child in orders_to_ship]
        except Exception:
            logger.exception(
                "Shipping failed for paid order %s",
                ship_order.order_number
            )

            return Response({
                "success": True,
                "message": (
                    "Payment verified successfully. "
                    "Shipping requires reconciliation."
                ),
                "data": {
                    "checkout_id": checkout.id if checkout else None,
                    "ship_order_id": ship_order.id,
                    "payment_status": True,
                    "shipping_status": "RECONCILIATION_REQUIRED"
                }
            }, status=status.HTTP_200_OK)

        # STEP 6: Final response
        ship_order.refresh_from_db()

        return Response({
            "success": True,
            "message": (
                "Payment verified. Order is awaiting admin confirmation."
            ),
            "data": {
                "ship_order_id": ship_order.id,
                "order_number": ship_order.order_number,
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "amount": str(payment.amount),
                "currency": payment.currency,
                "payment_method": payment.payment_method,
                "payment_status": ship_order.payment_status,
                "order_status": ship_order.status,
                "status": "success",
                "checkout_id": checkout.id if checkout else None,
                "shipping": shipping_results if checkout else shipping_results[0],
            }
        }, status=status.HTTP_200_OK)


class PropertySubscriptionCreateOrderAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request):

        try:

            property_id = request.data.get("property_id")
            plan_id = request.data.get("plan_id")

            if not property_id:
                return Response(
                    {
                        "success": False,
                        "message": "property_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not plan_id:
                return Response(
                    {
                        "success": False,
                        "message": "plan_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                property_obj = Property.objects.get(
                    id=property_id
                )
            except Property.DoesNotExist:
                return Response(
                    {
                        "success": False,
                        "message": "Property not found"
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            try:
                plan = PropertySubscriptionPlan.objects.get(
                    id=plan_id,
                    is_active=True
                )
            except PropertySubscriptionPlan.DoesNotExist:
                return Response(
                    {
                        "success": False,
                        "message": "Subscription plan not found"
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # Admin properties do not need subscription
            if property_obj.source == "admin":

                return Response(
                    {
                        "success": False,
                        "message": "Admin created property does not require subscription"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Already active
            if property_obj.subscription_active:

                return Response(
                    {
                        "success": False,
                        "message": "Subscription is already active"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            razorpay_client = razorpay.Client(
                auth=(
                    settings.RAZORPAY_KEY_ID,
                    settings.RAZORPAY_KEY_SECRET
                )
            )

            amount = int(
                plan.price * 100
            )

            razorpay_order = razorpay_client.order.create(
                data={
                    "amount": amount,
                    "currency": "INR",
                    "receipt": f"property_{property_obj.id}_plan_{plan.id}",
                    "notes": {
                        "property_id": str(property_obj.id),
                        "plan_id": str(plan.id),
                        "user_id": str(request.user.id)
                    }
                }
            )

            payment = PropertySubscriptionPayment.objects.create(
                property=property_obj,
                plan=plan,
                user=request.user,
                amount=plan.price,
                razorpay_order_id=razorpay_order["id"],
                status="created"
            )

            return Response(
                {
                    "success": True,
                    "message": "Razorpay order created successfully",

                    "data": {
                        "payment_id": payment.id,

                        "property_id": property_obj.id,

                        "plan_id": plan.id,
                        "plan_name": plan.name,
                        "days": plan.days,
                        "amount": plan.price,

                        "razorpay_order_id": razorpay_order["id"],

                        "razorpay_key": settings.RAZORPAY_KEY_ID,

                        "currency": "INR"
                    }
                },
                status=status.HTTP_201_CREATED
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Failed to create Razorpay order",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class PropertySubscriptionVerifyAPIView(APIView):

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):

        try:
            razorpay_order_id = request.data.get(
                "razorpay_order_id"
            )

            razorpay_payment_id = request.data.get(
                "razorpay_payment_id"
            )

            razorpay_signature = request.data.get(
                "razorpay_signature"
            )

            if not razorpay_order_id:
                return Response(
                    {
                        "success": False,
                        "message": "razorpay_order_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not razorpay_payment_id:
                return Response(
                    {
                        "success": False,
                        "message": "razorpay_payment_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not razorpay_signature:
                return Response(
                    {
                        "success": False,
                        "message": "razorpay_signature is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                payment = (
                    PropertySubscriptionPayment.objects
                    .select_for_update()
                    .select_related(
                        "user",
                        "property",
                        "plan"
                    )
                    .get(
                        razorpay_order_id=razorpay_order_id,
                        user=request.user
                    )
                )

            except PropertySubscriptionPayment.DoesNotExist:
                return Response(
                    {
                        "success": False,
                        "message": "Payment order not found"
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # Prevent duplicate verification and WhatsApp messages.
            if payment.status == "paid":
                return Response(
                    {
                        "success": True,
                        "message": "Payment already verified",
                        "data": {
                            "property_id": payment.property.id,
                            "subscription_active": (
                                payment.property.subscription_active
                            ),
                            "subscription_expiry_date": (
                                payment.property.subscription_expiry_date
                            )
                        }
                    },
                    status=status.HTTP_200_OK
                )

            razorpay_client = razorpay.Client(
                auth=(
                    settings.RAZORPAY_KEY_ID,
                    settings.RAZORPAY_KEY_SECRET
                )
            )

            # Verify Razorpay signature.
            razorpay_client.utility.verify_payment_signature(
                {
                    "razorpay_order_id": razorpay_order_id,
                    "razorpay_payment_id": razorpay_payment_id,
                    "razorpay_signature": razorpay_signature
                }
            )

            property_obj = payment.property
            plan = payment.plan

            now = timezone.now()

            # Capture the previous listing expiry before updating.
            existing_expiries = [
                expiry
                for expiry in [
                    property_obj.expiry_date,
                    property_obj.subscription_expiry_date
                ]
                if expiry is not None
            ]

            previous_expiry = (
                max(existing_expiries)
                if existing_expiries
                else None
            )

            # Preserve remaining validity when renewing.
            future_expiries = [
                expiry
                for expiry in existing_expiries
                if expiry > now
            ]

            base_date = (
                max(future_expiries)
                if future_expiries
                else now
            )

            new_expiry = base_date + timedelta(
                days=plan.days
            )

            # Update payment.
            payment.razorpay_payment_id = razorpay_payment_id
            payment.status = "paid"
            payment.paid_at = now

            payment.save(
                update_fields=[
                    "razorpay_payment_id",
                    "status",
                    "paid_at"
                ]
            )

            # Activate and extend property subscription.
            property_obj.subscription_active = True
            property_obj.subscription_required = False

            property_obj.expiry_date = new_expiry
            property_obj.subscription_expiry_date = new_expiry

            property_obj.save(
                update_fields=[
                    "subscription_active",
                    "subscription_required",
                    "expiry_date",
                    "subscription_expiry_date",
                    "updated_at"
                ]
            )

            # Send WhatsApp only after the transaction commits.
            transaction.on_commit(
                lambda: send_property_subscription_success_message(
                    payment=payment,
                    previous_expiry=previous_expiry,
                    new_expiry=new_expiry
                )
            )

            return Response(
                {
                    "success": True,
                    "message": "Subscription activated successfully",

                    "data": {
                        "property_id": property_obj.id,
                        "property_title": property_obj.title,

                        "plan": {
                            "id": plan.id,
                            "name": plan.name,
                            "days": plan.days,
                            "amount": plan.price
                        },

                        "previous_expiry_date": previous_expiry,
                        "subscription_expiry_date": new_expiry,

                        "razorpay_payment_id": razorpay_payment_id,
                        "razorpay_order_id": razorpay_order_id,

                        "subscription_active": True,
                        "subscription_required": False
                    }
                },
                status=status.HTTP_200_OK
            )

        except razorpay.errors.SignatureVerificationError:
            return Response(
                {
                    "success": False,
                    "message": "Invalid Razorpay payment signature"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception as e:
            return Response(
                {
                    "success": False,
                    "message": "Payment verification failed",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class PropertySubscriptionPlanCreateAPIView(APIView):

    def post(self, request):

        try:
            name = request.data.get("name")
            days = request.data.get("days")
            price = request.data.get("price")

            # Required fields
            if not name:
                return Response(
                    {
                        "success": False,
                        "message": "Plan name is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if days is None:
                return Response(
                    {
                        "success": False,
                        "message": "days is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if price is None:
                return Response(
                    {
                        "success": False,
                        "message": "price is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Validate days
            try:
                days = int(days)
            except (ValueError, TypeError):
                return Response(
                    {
                        "success": False,
                        "message": "days must be a valid number"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if days <= 0:
                return Response(
                    {
                        "success": False,
                        "message": "days must be greater than 0"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Validate price
            try:
                price = float(price)
            except (ValueError, TypeError):
                return Response(
                    {
                        "success": False,
                        "message": "price must be a valid number"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if price <= 0:
                return Response(
                    {
                        "success": False,
                        "message": "price must be greater than 0"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Check duplicate active plan
            if PropertySubscriptionPlan.objects.filter(
                name__iexact=name.strip(),
                is_active=True
            ).exists():

                return Response(
                    {
                        "success": False,
                        "message": "An active plan with this name already exists"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Create plan
            plan = PropertySubscriptionPlan.objects.create(
                name=name.strip(),
                days=days,
                price=price,
                is_active=True
            )

            return Response(
                {
                    "success": True,
                    "message": "Property subscription plan created successfully",
                    "data": {
                        "id": plan.id,
                        "name": plan.name,
                        "days": plan.days,
                        "price": plan.price,
                        "is_active": plan.is_active,
                        "created_at": plan.created_at,
                        "updated_at": plan.updated_at
                    }
                },
                status=status.HTTP_201_CREATED
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Failed to create property subscription plan",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class PropertySubscriptionPlanListAPIView(APIView):

    def post(self, request):

        try:
            plans = PropertySubscriptionPlan.objects.filter(
                is_active=True
            ).order_by("days", "price")

            data = []

            for plan in plans:
                data.append(
                    {
                        "id": plan.id,
                        "name": plan.name,
                        "days": plan.days,
                        "price": plan.price,
                        "is_active": plan.is_active,
                        "created_at": plan.created_at,
                        "updated_at": plan.updated_at
                    }
                )

            return Response(
                {
                    "success": True,
                    "message": "Property subscription plans fetched successfully",
                    "count": plans.count(),
                    "data": data
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Failed to fetch property subscription plans",
                    "error": str(e),
                    "data": []
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class PropertySubscriptionPlanUpdateAPIView(APIView):

    def post(self, request):

        try:
            plan_id = request.data.get("id")

            if not plan_id:
                return Response(
                    {
                        "success": False,
                        "message": "Plan id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                plan = PropertySubscriptionPlan.objects.get(
                    id=plan_id
                )
            except PropertySubscriptionPlan.DoesNotExist:
                return Response(
                    {
                        "success": False,
                        "message": "Subscription plan not found"
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # Get request values
            name = request.data.get("name")
            days = request.data.get("days")
            price = request.data.get("price")
            is_active = request.data.get("is_active")

            # Update name
            if name is not None:

                name = str(name).strip()

                if not name:
                    return Response(
                        {
                            "success": False,
                            "message": "Plan name cannot be empty"
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Duplicate name check
                if PropertySubscriptionPlan.objects.filter(
                    name__iexact=name,
                    is_active=True
                ).exclude(
                    id=plan.id
                ).exists():

                    return Response(
                        {
                            "success": False,
                            "message": "An active plan with this name already exists"
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                plan.name = name

            # Update days
            if days is not None:

                try:
                    days = int(days)
                except (ValueError, TypeError):

                    return Response(
                        {
                            "success": False,
                            "message": "days must be a valid number"
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if days <= 0:
                    return Response(
                        {
                            "success": False,
                            "message": "days must be greater than 0"
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                plan.days = days

            # Update price
            if price is not None:

                try:
                    price = float(price)
                except (ValueError, TypeError):

                    return Response(
                        {
                            "success": False,
                            "message": "price must be a valid number"
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if price <= 0:
                    return Response(
                        {
                            "success": False,
                            "message": "price must be greater than 0"
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                plan.price = price

            # Update active status
            if is_active is not None:

                if isinstance(is_active, str):
                    is_active = is_active.lower() in [
                        "true",
                        "1",
                        "yes"
                    ]

                plan.is_active = bool(is_active)

            plan.save()

            return Response(
                {
                    "success": True,
                    "message": "Property subscription plan updated successfully",
                    "data": {
                        "id": plan.id,
                        "name": plan.name,
                        "days": plan.days,
                        "price": plan.price,
                        "is_active": plan.is_active,
                        "created_at": plan.created_at,
                        "updated_at": plan.updated_at
                    }
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Failed to update property subscription plan",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )





class CustomerSubscriptionCreateOrderAPIView(APIView):
    permission_classes = [IsAuthenticated]


    def post(self, request):

        user = request.user

        plan_id = request.data.get("plan_id")

        if not plan_id:
            return Response({
                "success": False,
                "message": "plan_id is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            plan = CustomerSubscriptionPlan.objects.get(
                id=plan_id,
                is_active=True
            )
        except CustomerSubscriptionPlan.DoesNotExist:
            return Response({
                "success": False,
                "message": "Subscription plan not found or inactive."
            }, status=status.HTTP_404_NOT_FOUND)

        if plan.price is None or plan.price <= 0:
            return Response({
                "success": False,
                "message": "Invalid subscription plan price."
            }, status=status.HTTP_400_BAD_REQUEST)

        client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            )
        )

        amount = int(
            Decimal(plan.price) * Decimal("100")
        )

        razorpay_order = client.order.create({
            "amount": amount,
            "currency": "INR",
            "receipt": f"CUST_SUB_{user.id}_{plan.id}",
            "notes": {
                "user_id": str(user.id),
                "plan_id": str(plan.id)
            }
        })

        payment = CustomerSubscriptionPayment.objects.create(
            user=user,
            plan=plan,
            razorpay_order_id=razorpay_order["id"],
            amount=plan.price,
            status="created"
        )

        return Response({
            "success": True,
            "message": "Subscription order created successfully.",

            "payment_record_id": payment.id,

            "order": {
                "razorpay_order_id": razorpay_order["id"],
                "amount": plan.price,
                "amount_paise": amount,
                "currency": "INR",

                "plan_id": plan.id,
                "plan_name": plan.name,
                "enquiry_limit": plan.enquiry_limit,
                "duration_days": plan.duration_days
            },

            "razorpay": {
                "key_id": settings.RAZORPAY_KEY_ID
            }
        }, status=status.HTTP_201_CREATED)



class CustomerSubscriptionVerifyPaymentAPIView(APIView):

    @transaction.atomic
    def post(self, request):

        user = request.user

        razorpay_order_id = request.data.get(
            "razorpay_order_id"
        )

        razorpay_payment_id = request.data.get(
            "razorpay_payment_id"
        )

        razorpay_signature = request.data.get(
            "razorpay_signature"
        )

        if not razorpay_order_id:
            return Response({
                "success": False,
                "message": "razorpay_order_id is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not razorpay_payment_id:
            return Response({
                "success": False,
                "message": "razorpay_payment_id is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not razorpay_signature:
            return Response({
                "success": False,
                "message": "razorpay_signature is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        # -----------------------------------
        # Get Payment Record
        # -----------------------------------

        try:
            payment_record = (
                CustomerSubscriptionPayment.objects
                .select_for_update()
                .select_related("plan", "user")
                .get(
                    razorpay_order_id=razorpay_order_id
                )
            )

        except CustomerSubscriptionPayment.DoesNotExist:

            return Response({
                "success": False,
                "message": "Payment order not found."
            }, status=status.HTTP_404_NOT_FOUND)

        # -----------------------------------
        # Security Check
        # -----------------------------------

        if payment_record.user_id != user.id:

            return Response({
                "success": False,
                "message": "You are not authorized for this payment."
            }, status=status.HTTP_403_FORBIDDEN)

        # -----------------------------------
        # Already Successful
        # -----------------------------------

        if payment_record.status == "success":

            existing_subscription = (
                CustomerSubscription.objects
                .filter(
                    user=user,
                    plan=payment_record.plan
                )
                .order_by("-created_at")
                .first()
            )

            return Response({
                "success": True,
                "message": "Payment already verified.",
                "subscription_id": (
                    existing_subscription.id
                    if existing_subscription else None
                )
            }, status=status.HTTP_200_OK)

        # -----------------------------------
        # Razorpay Client
        # -----------------------------------

        client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            )
        )

        # -----------------------------------
        # Verify Signature
        # -----------------------------------

        try:

            client.utility.verify_payment_signature({
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature
            })

        except razorpay.errors.SignatureVerificationError:

            payment_record.status = "failed"
            payment_record.razorpay_payment_id = (
                razorpay_payment_id
            )
            payment_record.razorpay_signature = (
                razorpay_signature
            )

            payment_record.save(
                update_fields=[
                    "status",
                    "razorpay_payment_id",
                    "razorpay_signature",
                    "updated_at"
                ]
            )

            return Response({
                "success": False,
                "message": "Payment signature verification failed."
            }, status=status.HTTP_400_BAD_REQUEST)

        # -----------------------------------
        # Payment Verified
        # -----------------------------------

        plan = payment_record.plan

        now = timezone.now()

        # -----------------------------------
        # Deactivate OLD subscriptions
        # -----------------------------------

        CustomerSubscription.objects.filter(
            user=user,
            is_active=True
        ).update(
            is_active=False
        )

        # -----------------------------------
        # New Subscription Dates
        # -----------------------------------

        start_date = now

        end_date = (
            start_date +
            timedelta(days=plan.duration_days)
        )

        # -----------------------------------
        # CREATE NEW SUBSCRIPTION
        #
        # enquiry_used = 0
        # This means FULL limit is available
        # -----------------------------------

        subscription = CustomerSubscription.objects.create(
            user=user,
            plan=plan,

            start_date=start_date,
            end_date=end_date,

            enquiry_limit=plan.enquiry_limit,

            enquiry_used=0,

            is_active=True
        )

        # -----------------------------------
        # Update Payment
        # -----------------------------------

        payment_record.razorpay_payment_id = (
            razorpay_payment_id
        )

        payment_record.razorpay_signature = (
            razorpay_signature
        )

        payment_record.status = "success"

        payment_record.save(
            update_fields=[
                "razorpay_payment_id",
                "razorpay_signature",
                "status",
                "updated_at"
            ]
        )

        # Send WhatsApp notification after successful DB commit.
        transaction.on_commit(
            lambda: send_customer_subscription_success_message(
                payment_record=payment_record,
                subscription=subscription
            )
        )

        # -----------------------------------
        # SUCCESS RESPONSE
        # -----------------------------------

        return Response({

            "success": True,

            "message": (
                "Payment verified and subscription "
                "activated successfully."
            ),

            "subscription": {

                "id": subscription.id,

                "plan_id": plan.id,

                "plan_name": plan.name,

                "price": str(plan.price),

                "enquiry_limit": (
                    subscription.enquiry_limit
                ),

                "enquiry_used": (
                    subscription.enquiry_used
                ),

                "remaining_enquiries": (
                    subscription.remaining_enquiries
                ),

                "start_date": (
                    subscription.start_date
                ),

                "end_date": (
                    subscription.end_date
                ),

                "is_active": (
                    subscription.is_active
                )
            },

            "payment": {

                "razorpay_order_id": (
                    payment_record.razorpay_order_id
                ),

                "razorpay_payment_id": (
                    payment_record.razorpay_payment_id
                ),

                "status": (
                    payment_record.status
                )
            }

        }, status=status.HTTP_200_OK)


class CustomerSubscriptionPlanCreateAPIView(APIView):

    def post(self, request):

        name = request.data.get("name")
        price = request.data.get("price")
        enquiry_limit = request.data.get("enquiry_limit")
        duration_days = request.data.get("duration_days")

        # -------------------------
        # Validation
        # -------------------------

        if not name:
            return Response({
                "success": False,
                "message": "name is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if price is None:
            return Response({
                "success": False,
                "message": "price is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if enquiry_limit is None:
            return Response({
                "success": False,
                "message": "enquiry_limit is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        if duration_days is None:
            return Response({
                "success": False,
                "message": "duration_days is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        # -------------------------
        # Numeric Validation
        # -------------------------

        try:
            price = float(price)
            enquiry_limit = int(enquiry_limit)
            duration_days = int(duration_days)
        except (ValueError, TypeError):

            return Response({
                "success": False,
                "message": "price, enquiry_limit and duration_days must be valid numbers."
            }, status=status.HTTP_400_BAD_REQUEST)

        if price < 0:
            return Response({
                "success": False,
                "message": "price cannot be negative."
            }, status=status.HTTP_400_BAD_REQUEST)

        if enquiry_limit <= 0:
            return Response({
                "success": False,
                "message": "enquiry_limit must be greater than 0."
            }, status=status.HTTP_400_BAD_REQUEST)

        if duration_days <= 0:
            return Response({
                "success": False,
                "message": "duration_days must be greater than 0."
            }, status=status.HTTP_400_BAD_REQUEST)

        # -------------------------
        # Duplicate Plan Check
        # -------------------------

        if CustomerSubscriptionPlan.objects.filter(
            name__iexact=name.strip()
        ).exists():

            return Response({
                "success": False,
                "message": "Subscription plan with this name already exists."
            }, status=status.HTTP_400_BAD_REQUEST)

        # -------------------------
        # Create Plan
        # -------------------------

        plan = CustomerSubscriptionPlan.objects.create(
            name=name.strip(),
            price=price,
            enquiry_limit=enquiry_limit,
            duration_days=duration_days,
            is_active=True
        )

        # -------------------------
        # Response
        # -------------------------

        return Response({
            "success": True,
            "message": "Customer subscription plan created successfully.",

            "data": {
                "id": plan.id,
                "name": plan.name,
                "price": str(plan.price),
                "enquiry_limit": plan.enquiry_limit,
                "duration_days": plan.duration_days,
                "is_active": plan.is_active,
                "created_at": plan.created_at,
                "updated_at": plan.updated_at
            }
        }, status=status.HTTP_201_CREATED)



class CustomerSubscriptionPlanListAPIView(APIView):

    def post(self, request):

        plans = CustomerSubscriptionPlan.objects.filter(
            is_active=True
        ).order_by("price")

        data = []

        for plan in plans:
            data.append({
                "id": plan.id,
                "name": plan.name,
                "price": str(plan.price),
                "enquiry_limit": plan.enquiry_limit,
                "duration_days": plan.duration_days,
                "is_active": plan.is_active,
                "created_at": plan.created_at,
                "updated_at": plan.updated_at
            })

        return Response({
            "success": True,
            "message": "Customer subscription plans fetched successfully.",
            "count": len(data),
            "data": data
        }, status=status.HTTP_200_OK)


class CustomerSubscriptionPlanUpdateAPIView(APIView):

    def post(self, request):

        plan_id = request.data.get("id")

        if not plan_id:
            return Response({
                "success": False,
                "message": "id is required."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            plan = CustomerSubscriptionPlan.objects.get(
                id=plan_id
            )
        except CustomerSubscriptionPlan.DoesNotExist:
            return Response({
                "success": False,
                "message": "Subscription plan not found."
            }, status=status.HTTP_404_NOT_FOUND)

        # -------------------------
        # Get Request Data
        # -------------------------

        name = request.data.get("name")
        price = request.data.get("price")
        enquiry_limit = request.data.get("enquiry_limit")
        duration_days = request.data.get("duration_days")
        is_active = request.data.get("is_active")

        # -------------------------
        # Name
        # -------------------------

        if name is not None:

            name = str(name).strip()

            if not name:
                return Response({
                    "success": False,
                    "message": "name cannot be empty."
                }, status=status.HTTP_400_BAD_REQUEST)

            # Duplicate check
            if CustomerSubscriptionPlan.objects.filter(
                name__iexact=name
            ).exclude(
                id=plan.id
            ).exists():

                return Response({
                    "success": False,
                    "message": "Subscription plan with this name already exists."
                }, status=status.HTTP_400_BAD_REQUEST)

            plan.name = name

        # -------------------------
        # Price
        # -------------------------

        if price is not None:

            try:
                price = float(price)
            except (ValueError, TypeError):

                return Response({
                    "success": False,
                    "message": "price must be a valid number."
                }, status=status.HTTP_400_BAD_REQUEST)

            if price < 0:

                return Response({
                    "success": False,
                    "message": "price cannot be negative."
                }, status=status.HTTP_400_BAD_REQUEST)

            plan.price = price

        # -------------------------
        # Enquiry Limit
        # -------------------------

        if enquiry_limit is not None:

            try:
                enquiry_limit = int(enquiry_limit)
            except (ValueError, TypeError):

                return Response({
                    "success": False,
                    "message": "enquiry_limit must be a valid integer."
                }, status=status.HTTP_400_BAD_REQUEST)

            if enquiry_limit <= 0:

                return Response({
                    "success": False,
                    "message": "enquiry_limit must be greater than 0."
                }, status=status.HTTP_400_BAD_REQUEST)

            plan.enquiry_limit = enquiry_limit

        # -------------------------
        # Duration
        # -------------------------

        if duration_days is not None:

            try:
                duration_days = int(duration_days)
            except (ValueError, TypeError):

                return Response({
                    "success": False,
                    "message": "duration_days must be a valid integer."
                }, status=status.HTTP_400_BAD_REQUEST)

            if duration_days <= 0:

                return Response({
                    "success": False,
                    "message": "duration_days must be greater than 0."
                }, status=status.HTTP_400_BAD_REQUEST)

            plan.duration_days = duration_days

        # -------------------------
        # Active / Inactive
        # -------------------------

        if is_active is not None:

            if isinstance(is_active, str):

                is_active = is_active.lower() in [
                    "true",
                    "1",
                    "yes"
                ]

            plan.is_active = bool(is_active)

        # -------------------------
        # Save
        # -------------------------

        plan.save()

        # -------------------------
        # Response
        # -------------------------

        return Response({

            "success": True,

            "message": "Customer subscription plan updated successfully.",

            "data": {
                "id": plan.id,
                "name": plan.name,
                "price": str(plan.price),
                "enquiry_limit": plan.enquiry_limit,
                "duration_days": plan.duration_days,
                "is_active": plan.is_active,
                "created_at": plan.created_at,
                "updated_at": plan.updated_at
            }

        }, status=status.HTTP_200_OK)



class CustomerMySubscriptionsAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user
        now = timezone.now()

        subscriptions = (
            CustomerSubscription.objects
            .filter(user=user)
            .select_related("plan")
            .order_by("-created_at")
        )

        data = []

        for subscription in subscriptions:

            # ---------------------------------------
            # CURRENT STATUS
            # ---------------------------------------

            if (
                subscription.is_active
                and subscription.start_date <= now
                and subscription.end_date >= now
            ):
                current_status = "active"

            elif subscription.end_date < now:
                current_status = "expired"

            else:
                current_status = "inactive"

            # ---------------------------------------
            # REMAINING ENQUIRIES
            # ---------------------------------------

            remaining_enquiries = max(
                subscription.enquiry_limit -
                subscription.enquiry_used,
                0
            )

            data.append({

                "subscription_id":
                    subscription.id,

                "plan": {
                    "id":
                        subscription.plan.id,

                    "name":
                        subscription.plan.name,

                    "price":
                        str(subscription.plan.price),

                    "enquiry_limit":
                        subscription.plan.enquiry_limit,

                    "duration_days":
                        subscription.plan.duration_days
                },

                "price":
                    str(subscription.plan.price),

                "enquiry_limit":
                    subscription.enquiry_limit,

                "enquiry_used":
                    subscription.enquiry_used,

                "remaining_enquiries":
                    remaining_enquiries,

                "start_date":
                    subscription.start_date,

                "end_date":
                    subscription.end_date,

                "is_active":
                    subscription.is_active,

                "status":
                    current_status,

                "created_at":
                    subscription.created_at,

                "updated_at":
                    subscription.updated_at
            })

        # ---------------------------------------
        # CURRENT ACTIVE SUBSCRIPTION
        # ---------------------------------------

        active_subscription = next(
            (
                item
                for item in data
                if item["status"] == "active"
            ),
            None
        )

        return Response(
            {
                "success": True,

                "message":
                    "My subscriptions fetched successfully.",

                "current_subscription":
                    active_subscription,

                "total_subscriptions":
                    len(data),

                "subscriptions":
                    data
            },
            status=status.HTTP_200_OK
        )


from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from olx.models import BazaarCommunicationPlan

from .models import BazaarCommunicationPayment
from .serializers import (
    BazaarCommunicationCreateOrderSerializer,
    BazaarCommunicationVerifyPaymentSerializer,
    BazaarCommunicationPaymentSerializer,
)
from .services.bazaar_communication_payment import (
    BazaarCommunicationPaymentService,
)

# ============================================================
# 1. CREATE RAZORPAY ORDER
# POST /api/payments/bazaar-communication/create-order/
# ============================================================

class BazaarCommunicationCreateOrderAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = BazaarCommunicationCreateOrderSerializer(
            data=request.data
        )
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "message": "Invalid payment order request.",
                    "errors": serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        plan = serializer.context["plan"]

        try:
            result = BazaarCommunicationPaymentService.create_order(
                user=request.user,
                plan=plan,
            )
            payment = result["payment"]
            subscription = result["subscription"]
            razorpay_order = result["razorpay_order"]

            return Response(
                {
                    "success": True,
                    "message": "Razorpay order created successfully.",
                    "data": {
                        "payment_id": payment.id,
                        "subscription_id": subscription.id,
                        "plan_id": plan.id,
                        "plan_name": plan.name,
                        "razorpay_key_id": result["key_id"],
                        "razorpay_order_id": razorpay_order["id"],
                        "amount": str(payment.amount),
                        "amount_in_paise": razorpay_order["amount"],
                        "currency": payment.currency,
                        "payment_status": payment.status,
                    },
                },
                status=status.HTTP_201_CREATED,
            )

        except Exception as exc:
            # DRF validation exceptions should retain their proper
            # HTTP status and error structure.
            from rest_framework.exceptions import APIException

            if isinstance(exc, APIException):
                raise

            # Log the detailed exception server-side in production.
            return Response(
                {
                    "success": False,
                    "message": "Unable to create the payment order.",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

# ============================================================
# 2. VERIFY RAZORPAY PAYMENT
# POST /api/payments/bazaar-communication/verify-payment/
#
# Request:
# {
#     "razorpay_order_id": "order_xxxxx",
#     "razorpay_payment_id": "pay_xxxxx",
#     "razorpay_signature": "xxxxx"
# }
# ============================================================

class BazaarCommunicationVerifyPaymentAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = BazaarCommunicationVerifyPaymentSerializer(
            data=request.data
        )
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "message": "Invalid payment verification request.",
                    "errors": serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data

        try:
            result = (
                BazaarCommunicationPaymentService.verify_payment(
                    user=request.user,
                    razorpay_order_id=validated_data[
                        "razorpay_order_id"
                    ],
                    razorpay_payment_id=validated_data[
                        "razorpay_payment_id"
                    ],
                    razorpay_signature=validated_data[
                        "razorpay_signature"
                    ],
                )
            )
            payment = result["payment"]
            subscription = result["subscription"]

            # Send WhatsApp only for newly verified payments.
            # Do not send again for already verified payments.

            if not result.get("already_verified"):

                transaction.on_commit(
                    lambda: send_bazaar_communication_subscription_message(
                        payment=payment,
                        subscription=subscription
                    )
                )

            return Response(
                {
                    "success": True,
                    "message": (
                        "Payment was already verified successfully."
                        if result.get("already_verified")
                        else "Payment verified and subscription activated."
                    ),
                    "data": {
                        "payment_id": payment.id,
                        "razorpay_order_id": payment.razorpay_order_id,
                        "razorpay_payment_id": payment.razorpay_payment_id,
                        "payment_status": payment.status,
                        "amount": str(payment.amount),
                        "currency": payment.currency,
                        "paid_at": payment.paid_at,
                        "subscription": {
                            "id": subscription.id,
                            "plan_id": subscription.plan_id,
                            "plan_name": subscription.plan.name,
                            "status": subscription.status,
                            "starts_at": subscription.starts_at,
                            "expires_at": subscription.expires_at,
                            "duration_days": (
                                subscription.duration_days_snapshot
                            ),
                        },
                    },
                },
                status=status.HTTP_200_OK,
            )

        except Exception as exc:
            from rest_framework.exceptions import APIException

            if isinstance(exc, APIException):
                raise

            # Do not expose internal Razorpay errors or credentials.
            return Response(
                {
                    "success": False,
                    "message": "Unable to verify the payment.",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

# ============================================================
# 3. PAYMENT HISTORY
# POST /api/payments/bazaar-communication/history/
#
# Optional request:
# {
#     "status": "paid",
#     "page": 1,
#     "page_size": 20
# }
# ============================================================

class BazaarCommunicationPaymentHistoryAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        payments = (
            BazaarCommunicationPayment.objects
            .filter(user=request.user)
            .select_related("plan", "subscription")
            .order_by("-created_at")
        )
        payment_status = request.data.get("status")

        if payment_status:
            valid_statuses = {
                choice[0]
                for choice in BazaarCommunicationPayment.Status.choices
            }
            if payment_status not in valid_statuses:
                return Response(
                    {
                        "success": False,
                        "message": "Invalid payment status.",
                        "valid_statuses": sorted(valid_statuses),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            payments = payments.filter(status=payment_status)

        try:
            page = int(request.data.get("page", 1))
            page_size = int(request.data.get("page_size", 20))
            if page < 1 or page_size < 1 or page_size > 100:
                raise ValueError
        except (ValueError, TypeError):
            return Response(
                {
                    "success": False,
                    "message": (
                        "page must be positive and page_size "
                        "must be between 1 and 100."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        total_count = payments.count()
        start = (page - 1) * page_size
        end = start + page_size
        serializer = BazaarCommunicationPaymentSerializer(
            payments[start:end],
            many=True,
        )

        return Response(
            {
                "success": True,
                "count": total_count,
                "page": page,
                "page_size": page_size,
                "total_pages": (
                    (total_count + page_size - 1) // page_size
                ),
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )


class RazorpayWebhookAPIView(APIView):
    """Razorpay server-to-server callback for shipping checkout payments.

    Configure in the Razorpay dashboard: URL ``/payment/razorpay/webhook/``,
    events ``payment.captured``, ``order.paid`` and ``payment.failed``, and
    the same secret as ``RAZORPAY_WEBHOOK_SECRET``.
    """

    authentication_classes = []
    permission_classes = []

    def post(self, request):
        import json
        from payment.services import razorpay_webhook

        secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
        if not secret:
            logger.error("RAZORPAY_WEBHOOK_SECRET is not configured.")
            return Response(
                {"success": False, "message": "Webhook is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        raw_body = request.body
        signature = request.headers.get("X-Razorpay-Signature", "")
        if not razorpay_webhook.signature_is_valid(raw_body, signature, secret):
            logger.warning("Razorpay webhook rejected: invalid signature.")
            return Response(
                {"success": False, "message": "Invalid signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            body = json.loads(raw_body.decode("utf-8"))
            event = body.get("event")
            payload = body.get("payload") or {}
        except (ValueError, AttributeError):
            return Response(
                {"success": False, "message": "Invalid JSON."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if event not in razorpay_webhook.HANDLED_EVENTS:
            return Response({"success": True, "message": "Event ignored."})

        try:
            result = razorpay_webhook.handle_event(event, payload)
        except Exception:
            logger.exception("Razorpay webhook processing failed for %s", event)
            # Non-2xx makes Razorpay retry the delivery.
            return Response(
                {"success": False, "message": "Processing failed."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        logger.info("Razorpay webhook %s: %s", event, result)
        return Response({"success": True, "message": result})


def _is_admin_user(user):
    role_name = getattr(getattr(user, "role", None), "role_name", "")
    return bool(
        user.is_staff or user.is_superuser or str(role_name).lower() == "admin"
    )


class RazorpayRefundAPIView(APIView):
    """Admin approves the refund of one cancelled, paid PREPAID order.

    Body: ``{"order_id": <child order id>, "reason": "optional text"}``.
    Refunds the order's full amount to the original payment method.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from payment.services.refunds import RefundError, refund_order

        if not _is_admin_user(request.user):
            return Response({"success": False, "message": "Admin access required."},
                            status=status.HTTP_403_FORBIDDEN)

        order_id = request.data.get("order_id")
        if not order_id:
            return Response({"success": False, "message": "order_id is required."},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            refund = refund_order(order_id, request.user, request.data.get("reason", ""))
        except RefundError as exc:
            return Response({"success": False, "message": str(exc)}, status=exc.status_code)

        return Response({
            "success": True,
            "message": (
                "Refund completed." if refund.status == "processed"
                else "Refund initiated. It will complete in a few days."
            ),
            "data": {
                "refund_id": refund.id,
                "razorpay_refund_id": refund.razorpay_refund_id,
                "order_id": refund.order_id,
                "amount": str(refund.amount),
                "status": refund.status,
            },
        }, status=status.HTTP_201_CREATED)


class RazorpayRefundListAPIView(APIView):
    """Admin list of refunds and of cancelled/returned paid orders awaiting one."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from payment.models import RazorpayRefund

        if not _is_admin_user(request.user):
            return Response({"success": False, "message": "Admin access required."},
                            status=status.HTTP_403_FORBIDDEN)

        refunds = RazorpayRefund.objects.select_related("order").order_by("-id")
        wanted = request.data.get("status")
        if wanted:
            refunds = refunds.filter(status=wanted)

        awaiting = (
            ShipOrder.objects.filter(payment_method="PREPAID", payment_status=True, status__in=("CANCELLED", "RETURNED"))
            .exclude(razorpay_refunds__status__in=("pending", "processed"))
            .order_by("-id")
        )
        return Response({
            "success": True,
            "data": {
                "refunds": [{
                    "id": r.id, "order_id": r.order_id, "order_number": r.order.order_number,
                    "amount": str(r.amount), "status": r.status, "reason": r.reason,
                    "razorpay_refund_id": r.razorpay_refund_id,
                    "error": r.error_description, "created_at": r.created_at,
                } for r in refunds[:200]],
                "awaiting_refund": [{
                    "order_id": o.id, "order_number": o.order_number,
                    "amount": str(o.total_amount), "upi_id": o.UPI_ID,
                } for o in awaiting[:200]],
            },
        })

