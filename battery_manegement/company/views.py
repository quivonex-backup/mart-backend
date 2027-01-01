from decimal import Decimal

from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

from agreement.models import MarketingPartnerAgreement
from company.utils import send_upi_payout
from .models import Company, CompanyImage, CompanyPayment
from .serializers import CompanySerializer, CompanynameSerializer
from .s3_upload import upload_file_to_s3
from django.core.mail import send_mail
from django.conf import settings
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.permissions import IsAuthenticated
from company.serializers import CompanyListSerializer
from product.models import Product
import json
from decimal import Decimal
from django.db import transaction
from enquiry.models import BankDetails, MarketingPartner
from order.models import OrderItem
from company.shiprocket import create_company_pickup_location
from commission.models import MarketingPartnerWallet,MarketingPartnerWalletTransaction
import razorpay

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework_simplejwt.authentication import JWTAuthentication

from django.conf import settings
from django.core.mail import send_mail

# from .models import Company, CompanyImage, MarketingPartner
from .serializers import CompanySerializer
Client = razorpay.Client()
from battery_manegement.firebase import send_fcm_notification

# तुमच्या actual S3 utility चा import
# from company.utils import upload_file_to_s3


# class CompanyCreateAPIView(APIView):

#     authentication_classes = [JWTAuthentication]
#     permission_classes = [IsAuthenticated]
#     parser_classes = [MultiPartParser, FormParser]

#     def post(self, request):

#         # --------------------------------------------------
#         # 1. Validate Company Data
#         # --------------------------------------------------

#         serializer = CompanySerializer(data=request.data)

#         if not serializer.is_valid():
#             return Response(
#                 {
#                     "status": False,
#                     "message": "Validation failed",
#                     "errors": serializer.errors,
#                 },
#                 status=status.HTTP_400_BAD_REQUEST,
#             )

#         # --------------------------------------------------
#         # 2. Referral Code
#         # --------------------------------------------------

#         referral_code = request.data.get("referral_code")
#         marketing_partner_name = None

#         if referral_code:

#             try:
#                 partner = MarketingPartner.objects.get(
#                     referral_code=referral_code
#                 )

#                 marketing_partner_name = partner.full_name

#             except MarketingPartner.DoesNotExist:

#                 return Response(
#                     {
#                         "status": False,
#                         "message": "Invalid referral code",
#                     },
#                     status=status.HTTP_400_BAD_REQUEST,
#                 )

#         # --------------------------------------------------
#         # 3. Create Company
#         # --------------------------------------------------

#         company = serializer.save(
#             user=request.user,
#             referral_code=referral_code,
#             marketing_partner_name=marketing_partner_name,
#             payment_status="pending",
#         )

#         # --------------------------------------------------
#         # 4. Upload Logo
#         # --------------------------------------------------

#         logo = request.FILES.get("logo")

#         if logo:

#             logo_key = upload_file_to_s3(
#                 logo,
#                 "company/logo"
#             )

#             company.logo_s3_key = logo_key
#             company.save(update_fields=["logo_s3_key"])

#         # --------------------------------------------------
#         # 5. Upload Company Images
#         # --------------------------------------------------

#         images = request.FILES.getlist("images")

#         for image in images:

#             image_key = upload_file_to_s3(
#                 image,
#                 "company/images"
#             )

#             CompanyImage.objects.create(
#                 company=company,
#                 image_s3_key=image_key,
#             )

#         # --------------------------------------------------
#         # 6. Send FCM Notification
#         # --------------------------------------------------

#         try:

#             notification_sent = send_fcm_notification(
#                 user=request.user,
#                 title="Company Created Successfully",
#                 body=f"Your company '{company.name}' has been created successfully.",
#                 data={
#                     "type": "company_created",
#                     "company_id": str(company.id),
#                     "payment_status": "pending",
#                 }
#             )

#         except Exception as e:

#             notification_sent = False

#             print(
#                 "FCM Notification Error:",
#                 str(e)
#             )

#         # --------------------------------------------------
#         # 7. Send Email
#         # --------------------------------------------------

#         if company.email:

#             subject = "Welcome to QNX Mart B2B - Company Admin Panel"

#             message = f"""
# Dear {company.owner_name or company.name},

# Congratulations!

# Your company has been registered successfully on QNX Mart B2B.

# You can now access your Company Admin Panel using the link below:

# https://qnxmartb2b.com/companyadmin/

# ------------------------------------------------

# Company Name : {company.name}
# Login Email  : {company.email}

# ------------------------------------------------

# Thank you for choosing QNX Mart B2B.

# Regards,
# QNX Mart B2B Team
# """

#             try:

#                 send_mail(
#                     subject=subject,
#                     message=message,
#                     from_email=settings.DEFAULT_FROM_EMAIL,
#                     recipient_list=[company.email],
#                     fail_silently=False,
#                 )

#             except Exception as e:

#                 # Email fail झाला तरी company create झालेली आहे
#                 print(
#                     "Email Error:",
#                     str(e)
#                 )

#         # --------------------------------------------------
#         # 8. Response Serializer
#         # --------------------------------------------------

#         response_serializer = CompanySerializer(
#             company,
#             context={
#                 "request": request
#             },
#         )

#         # --------------------------------------------------
#         # 9. Final Response
#         # --------------------------------------------------

#         return Response(
#             {
#                 "status": True,
#                 "message": "Company created successfully. Payment pending.",
#                 "notification_sent": notification_sent,
#                 "data": response_serializer.data,
#             },
#             status=status.HTTP_201_CREATED,
#         )
def _pickup_verification_status(result):
    value = result.get("phone_verified") if result else None
    if value in (True, 1, "1"):
        return "verified"
    if value in (False, 0, "0"):
        return "unverified"
    return "unknown"


class CompanyCreateAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    parser_classes = [
        MultiPartParser,
        FormParser
    ]

    def post(self, request):

        # --------------------------------------------------
        # 1. REGISTRATION TYPE
        # --------------------------------------------------

        registration_type = request.data.get(
            "registration_type",
            "paid"
        )

        if registration_type not in [
            "free",
            "paid"
        ]:

            return Response(
                {
                    "status": False,
                    "message": (
                        "registration_type must be "
                        "'free' or 'paid'"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # --------------------------------------------------
        # 2. VALIDATE COMPANY DATA
        # --------------------------------------------------

        serializer = CompanySerializer(
            data=request.data
        )

        if not serializer.is_valid():

            return Response(
                {
                    "status": False,
                    "message": "Validation failed",
                    "errors": serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # 3. REFERRAL CODE
        # --------------------------------------------------

        referral_code = request.data.get(
            "referral_code"
        )

        marketing_partner_name = None

        if referral_code:

            try:

                partner = MarketingPartner.objects.get(
                    referral_code=referral_code
                )

                marketing_partner_name = partner.full_name

            except MarketingPartner.DoesNotExist:

                return Response(
                    {
                        "status": False,
                        "message": "Invalid referral code",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # --------------------------------------------------
        # 4. PAYMENT STATUS
        # --------------------------------------------------

        if registration_type == "free":

            payment_status = "paid"

        else:

            payment_status = "pending"

        # --------------------------------------------------
        # 5. CREATE COMPANY
        # --------------------------------------------------

        company = serializer.save(
            user=request.user,
            referral_code=referral_code,
            marketing_partner_name=marketing_partner_name,
            registration_type=registration_type,
            payment_status=payment_status,
        )

        # Register the pickup address as part of company creation so the
        # company is ready for the later payment/order flow. Keep the company
        # row if Shiprocket is unavailable; the response provides the company
        # ID and retry endpoint so the user can correct details without
        # creating a duplicate company.
        try:
            shiprocket_pickup = create_company_pickup_location(company)
            pickup_code = shiprocket_pickup.get("pickup_location")
            if not pickup_code:
                raise Exception("Shiprocket did not return a pickup location code.")
            company.pickup_location = pickup_code
            company.save(update_fields=["pickup_location"])
        except Exception as exc:
            return Response(
                {
                    "status": False,
                    "message": (
                        "Company details were saved, but Shiprocket did not accept "
                        "the pickup address. Correct the details and retry pickup validation."
                    ),
                    "company_created": True,
                    "company_id": company.id,
                    "pickup_validation_endpoint": "/company/pickup/validate/",
                    "error": str(exc),
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # --------------------------------------------------
        # 6. UPLOAD LOGO
        # --------------------------------------------------

        logo = request.FILES.get("logo")

        if logo:

            logo_key = upload_file_to_s3(
                logo,
                "company/logo"
            )

            company.logo_s3_key = logo_key

            company.save(
                update_fields=[
                    "logo_s3_key"
                ]
            )

        # --------------------------------------------------
        # 7. UPLOAD COMPANY IMAGES
        # --------------------------------------------------

        images = request.FILES.getlist(
            "images"
        )

        for image in images:

            image_key = upload_file_to_s3(
                image,
                "company/images"
            )

            CompanyImage.objects.create(
                company=company,
                image_s3_key=image_key,
            )

        # --------------------------------------------------
        # 8. FCM
        # --------------------------------------------------

        try:

            notification_sent = send_fcm_notification(
                user=request.user,
                title="Company Created Successfully",
                body=(
                    f"Your company '{company.name}' "
                    "has been created successfully."
                ),
                data={
                    "type": "company_created",
                    "company_id": str(company.id),
                    "registration_type": registration_type,
                    "payment_status": payment_status,
                }
            )

        except Exception as e:

            notification_sent = False

            print(
                "FCM Notification Error:",
                str(e)
            )

        # --------------------------------------------------
        # 9. EMAIL
        # --------------------------------------------------

        if company.email:

            subject = (
                "Welcome to QNX Mart B2B - "
                "Company Admin Panel"
            )

            if registration_type == "free":

                payment_message = (
                    "Registration Type : FREE\n"
                    "Payment Required  : NO"
                )

            else:

                payment_message = (
                    "Registration Type : PAID\n"
                    "Payment Required  : YES"
                )

            message = f"""
Dear {company.owner_name or company.name},

Congratulations!

Your company has been registered successfully
on QNX Mart B2B.

Company Name : {company.name}
Login Email  : {company.email}

{payment_message}

You can access your Company Admin Panel:

https://qnxmartb2b.com/companyadmin/

Thank you for choosing QNX Mart B2B.

Regards,
QNX Mart B2B Team
"""

            try:

                send_mail(
                    subject=subject,
                    message=message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[
                        company.email
                    ],
                    fail_silently=False,
                )

            except Exception as e:

                print(
                    "Email Error:",
                    str(e)
                )

        # --------------------------------------------------
        # 10. RESPONSE
        # --------------------------------------------------

        response_serializer = CompanySerializer(
            company,
            context={
                "request": request
            }
        )

        return Response(
            {
                "status": True,

                "message": (
                    "Company registered successfully."
                    if registration_type == "free"
                    else
                    "Company created successfully. "
                    "Payment required."
                ),

                "registration_type": registration_type,

                "payment_required": (
                    registration_type == "paid"
                ),

                "shiprocket_pickup": shiprocket_pickup,
                "shiprocket_pickup_verification": _pickup_verification_status(shiprocket_pickup),

                "data": response_serializer.data,
            },
            status=status.HTTP_201_CREATED
        )

from payment.models import PaymentSetting
# class CreateCompanyPaymentOrderAPIView(APIView):

#     authentication_classes = [JWTAuthentication]
#     permission_classes = [IsAuthenticated]

#     def post(self, request):

#         company_id = request.data.get(
#             "company_id"
#         )

#         try:

#             company = Company.objects.get(
#                 id=company_id
#             )

#         except Company.DoesNotExist:

#             return Response({

#                 "status": False,

#                 "message": "Company not found"

#             }, status=status.HTTP_404_NOT_FOUND)

#         # =========================================
#         # GET PAYMENT SETTING
#         # =========================================

#         payment_setting = (
#             PaymentSetting.objects.filter(
#                 payment_type=(
#                     PaymentSetting.COMPANY_REGISTRATION
#                 ),
#                 is_active=True
#             )
#             .first()
#         )

#         if not payment_setting:

#             return Response({

#                 "status": False,

#                 "message": (
#                     "Company registration amount "
#                     "not configured"
#                 )

#             }, status=status.HTTP_404_NOT_FOUND)

#         # =========================================
#         # RUPEES TO PAISE
#         # =========================================

#         amount_in_paise = int(
#             payment_setting.amount * 100
#         )

#         client = razorpay.Client(

#             auth=(

#                 settings.RAZORPAY_KEY_ID,

#                 settings.RAZORPAY_KEY_SECRET

#             )

#         )

#         # =========================================
#         # CREATE RAZORPAY ORDER
#         # =========================================

#         order = client.order.create({

#             "amount": amount_in_paise,

#             "currency": "INR",

#             "payment_capture": 1

#         })

#         # =========================================
#         # SAVE ORDER
#         # =========================================

#         company.order_id = order["id"]

#         company.save(
#             update_fields=[
#                 "order_id"
#             ]
#         )

#         return Response({

#             "status": True,

#             "order_id": order["id"],

#             "amount": str(
#                 payment_setting.amount
#             ),

#             "amount_in_paise": (
#                 amount_in_paise
#             ),

#             "key": settings.RAZORPAY_KEY_ID,

#             "company_id": company.id

#         }, status=status.HTTP_200_OK)
        
class ValidateCompanyPickupAPIView(APIView):
    """Register/validate a company's pickup address before paid registration."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        company_id = request.data.get("company_id")
        if not company_id:
            return Response({"status": False, "message": "company_id is required."}, status=400)
        try:
            company = Company.objects.get(id=company_id, user=request.user)
        except Company.DoesNotExist:
            return Response({"status": False, "message": "Company not found."}, status=404)

        required = {
            "address": company.address,
            "city": company.district or company.taluka or company.village,
            "state": company.state,
            "pincode": company.pincode,
            "phone_number": company.phone_number,
            "email": company.email,
            "latitude": company.latitude,
            "longitude": company.longitude,
        }
        missing = [
            key for key, value in required.items()
            if value is None or (isinstance(value, str) and not value.strip())
        ]
        if missing:
            return Response({"status": False, "message": "Pickup address is incomplete.", "missing_fields": missing}, status=400)

        try:
            result = create_company_pickup_location(company)
        except Exception as exc:
            return Response({
                "status": False,
                "message": "Shiprocket could not validate/register this pickup address. Correct the pickup details before continuing.",
                "error": str(exc),
            }, status=502)

        pickup_code = result.get("pickup_location")
        if not pickup_code:
            return Response({"status": False, "message": "Shiprocket did not return a pickup location code."}, status=502)
        company.pickup_location = pickup_code
        company.save(update_fields=["pickup_location"])
        return Response({
            "status": True,
            "message": "Shiprocket accepted the pickup address.",
            "data": {"company_id": company.id, "pickup_location": pickup_code,
                     "pickup_pincode": company.pincode, "already_registered": result.get("already_exists", False),
                     "shiprocket_phone_verification": _pickup_verification_status(result)},
            "note": "Pickup-address verification remains controlled by Shiprocket. Courier availability is checked for each buyer destination at checkout.",
        }, status=200)


class CreateCompanyPaymentOrderAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        company_id = request.data.get(
            "company_id"
        )

        # =========================================
        # COMPANY
        # =========================================

        try:

            company = Company.objects.get(
                id=company_id,
                user=request.user
            )

        except Company.DoesNotExist:

            return Response(
                {
                    "status": False,
                    "message": "Company not found"
                },
                status=status.HTTP_404_NOT_FOUND
            )

        if not company.pickup_location:
            return Response({
                "status": False,
                "message": "Validate and register the pickup address before creating the company registration payment order.",
                "validation_endpoint": "/company/pickup/validate/",
            }, status=status.HTTP_400_BAD_REQUEST)

        # =========================================
        # CHECK FREE / PAID
        # =========================================

        if company.registration_type == "free":

            return Response(
                {
                    "status": False,
                    "message": (
                        "This company has free "
                        "registration. Payment is not required."
                    ),
                    "registration_type": "free",
                    "payment_required": False
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =========================================
        # ALREADY PAID
        # =========================================

        if company.payment_status == "paid":

            return Response(
                {
                    "status": False,
                    "message": (
                        "Company registration payment "
                        "is already completed."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # =========================================
        # PAYMENT SETTING
        # =========================================

        payment_setting = (
            PaymentSetting.objects.filter(
                payment_type=(
                    PaymentSetting.COMPANY_REGISTRATION
                ),
                is_active=True
            )
            .first()
        )

        if not payment_setting:

            return Response(
                {
                    "status": False,
                    "message": (
                        "Company registration amount "
                        "not configured"
                    )
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # =========================================
        # AMOUNT
        # =========================================

        amount_in_paise = int(
            payment_setting.amount * 100
        )

        # =========================================
        # RAZORPAY
        # =========================================

        client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            )
        )

        order = client.order.create(
            {
                "amount": amount_in_paise,
                "currency": "INR",
                "payment_capture": 1
            }
        )

        # =========================================
        # SAVE ORDER ID
        # =========================================

        company.order_id = order["id"]

        company.save(
            update_fields=[
                "order_id"
            ]
        )

        # =========================================
        # RESPONSE
        # =========================================

        return Response(
            {
                "status": True,
                "message": (
                    "Payment order created successfully."
                ),
                "registration_type": "paid",
                "payment_required": True,
                "order_id": order["id"],
                "amount": str(
                    payment_setting.amount
                ),
                "amount_in_paise": amount_in_paise,
                "key": settings.RAZORPAY_KEY_ID,
                "company_id": company.id
            },
            status=status.HTTP_200_OK
        )
from .shiprocket import create_company_pickup_location

class VerifyCompanyPaymentAPIView(APIView):

    authentication_classes = [
        JWTAuthentication
    ]

    permission_classes = [
        IsAuthenticated
    ]

    def post(self, request):

        try:

            # =====================================================
            # 1. REQUEST DATA
            # =====================================================

            payment_id = request.data.get(
                "payment_id"
            )

            order_id = request.data.get(
                "order_id"
            )

            signature = request.data.get(
                "signature"
            )

            company_id = request.data.get(
                "company_id"
            )

            # =====================================================
            # 2. VALIDATION
            # =====================================================

            if not payment_id:

                return Response(
                    {
                        "status": False,
                        "message": "payment_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not order_id:

                return Response(
                    {
                        "status": False,
                        "message": "order_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not signature:

                return Response(
                    {
                        "status": False,
                        "message": "signature is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not company_id:

                return Response(
                    {
                        "status": False,
                        "message": "company_id is required"
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # =====================================================
            # 3. GET COMPANY
            # =====================================================

            try:

                company = Company.objects.get(
                    id=company_id,
                    order_id=order_id
                )

            except Company.DoesNotExist:

                return Response(
                    {
                        "status": False,
                        "message": (
                            "Company not found for "
                            "this payment order"
                        ),
                        "company_id": company_id,
                        "order_id": order_id
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            # =====================================================
            # 4. SECURITY CHECK
            # =====================================================

            if company.user_id != request.user.id:

                return Response(
                    {
                        "status": False,
                        "message": (
                            "You do not have permission "
                            "for this company"
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            # =====================================================
            # 5. ALREADY PAID
            # =====================================================

            if company.payment_status == "paid":

                return Response(
                    {
                        "status": True,
                        "message": (
                            "Payment already verified"
                        ),
                        "company_id": company.id,
                        "payment_id": company.payment_id,
                        "payment_status": (
                            company.payment_status
                        )
                    },
                    status=status.HTTP_200_OK
                )

            # =====================================================
            # 6. RAZORPAY CLIENT
            # =====================================================

            client = razorpay.Client(
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            )
            )

            # =====================================================
            # 7. VERIFY RAZORPAY SIGNATURE
            # =====================================================

            try:

                client.utility.verify_payment_signature(
                    {
                        "razorpay_order_id": order_id,
                        "razorpay_payment_id": payment_id,
                        "razorpay_signature": signature
                    }
                )

            except Exception as e:

                return Response(
                    {
                        "status": False,
                        "message": (
                            "Payment signature "
                            "verification failed"
                        ),
                        "error": str(e)
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # =====================================================
            # 8. FETCH RAZORPAY ORDER
            # =====================================================

            try:

                razorpay_order = (
                    client.order.fetch(order_id)
                )

            except Exception as e:

                return Response(
                    {
                        "status": False,
                        "message": (
                            "Unable to fetch "
                            "Razorpay order"
                        ),
                        "error": str(e)
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # =====================================================
            # 9. GET PAYMENT AMOUNT
            # =====================================================

            razorpay_amount = (
                razorpay_order.get("amount")
            )

            if razorpay_amount is None:

                return Response(
                    {
                        "status": False,
                        "message": (
                            "Amount not found "
                            "in Razorpay order"
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            company_amount = (
                Decimal(str(razorpay_amount))
                / Decimal("100")
            ).quantize(
                Decimal("0.01")
            )

            # =====================================================
            # 10. FIND MARKETING PARTNER
            # =====================================================

            marketing_partner = None

            if company.referral_code:

                marketing_partner = (
                    MarketingPartner.objects
                    .filter(
                        referral_code=company.referral_code
                    )
                    .first()
                )

            # =====================================================
            # 11. FIND APPROVED AGREEMENT
            # =====================================================

            marketing_partner_agreement = None

            if marketing_partner:

                marketing_partner_agreement = (
                    marketing_partner
                    .marketing_partner_agreements
                    .filter(
                        status="approved"
                    )
                    .order_by(
                        "-created_at"
                    )
                    .first()
                )

            # =====================================================
            # 12. COMMISSION DEFAULT
            # =====================================================

            company_commission_percentage = (
                Decimal("0.00")
            )

            company_commission_amount = (
                Decimal("0.00")
            )

            # =====================================================
            # 13. CALCULATE COMPANY REGISTRATION COMMISSION
            # =====================================================

            if marketing_partner_agreement:

                company_commission_percentage = (
                    marketing_partner_agreement
                    .company_commission_percentage
                    or Decimal("0.00")
                )

                company_commission_percentage = (
                    Decimal(
                        str(
                            company_commission_percentage
                        )
                    )
                )

                # ---------------------------------------------
                # Commission calculation
                # ---------------------------------------------

                company_commission_amount = (
                    company_amount
                    * company_commission_percentage
                    / Decimal("100")
                ).quantize(
                    Decimal("0.01")
                )

            # =====================================================
            # 14. TRANSACTION
            # =====================================================

            with transaction.atomic():

                # =============================================
                # 14.1 UPDATE COMPANY PAYMENT
                # =============================================

                company.payment_id = payment_id

                company.payment_status = "paid"

                company.save(
                    update_fields=[
                        "payment_id",
                        "payment_status"
                    ]
                )

                # =============================================
                # 14.2 MARKETING PARTNER COMMISSION
                # =============================================

                if (
                    marketing_partner
                    and marketing_partner_agreement
                    and company_commission_amount > 0
                ):

                    # -----------------------------------------
                    # Get / Create Partner Wallet
                    # -----------------------------------------

                    partner_wallet, wallet_created = (
                        MarketingPartnerWallet.objects
                        .get_or_create(
                            marketing_partner=(
                                marketing_partner
                            )
                        )
                    )

                    # -----------------------------------------
                    # Credit Partner
                    # -----------------------------------------

                    partner_wallet.balance += (
                        company_commission_amount
                    )

                    partner_wallet.save(
                        update_fields=[
                            "balance",
                            "updated_at"
                        ]
                    )

                    # -----------------------------------------
                    # Transaction
                    # -----------------------------------------

                    MarketingPartnerWalletTransaction.objects.create(
                        wallet=partner_wallet,

                        company=company,

                        transaction_type="CREDIT",

                        amount=(
                            company_commission_amount
                        ),

                        commission_percentage=(
                            company_commission_percentage
                        ),

                        base_amount=(
                            company_amount
                        ),

                        commission_type=(
                            "COMPANY_REGISTRATION"
                        ),

                        description=(
                            f"Company registration "
                            f"commission for "
                            f"{company.name}. "
                            f"Company payment "
                            f"₹{company_amount}, "
                            f"commission "
                            f"{company_commission_percentage}%, "
                            f"commission amount "
                            f"₹{company_commission_amount}."
                        )
                    )

            # =====================================================
            # 15. CREATE SHIPROCKET PICKUP LOCATION
            # =====================================================

            shiprocket_result = {
                "success": bool(company.pickup_location),
                "pickup_location": company.pickup_location,
                "already_registered": True,
                "skipped_revalidation": bool(company.pickup_location),
            }

            shiprocket_error = None

            # Backward compatibility for payment orders created before pickup
            # registration moved into CompanyCreateAPIView.
            if not company.pickup_location:
                try:
                    shiprocket_result = create_company_pickup_location(company)
                    company.pickup_location = shiprocket_result.get("pickup_location")
                    if company.pickup_location:
                        company.save(update_fields=["pickup_location"])
                    else:
                        shiprocket_error = "Shiprocket did not return a pickup location code."
                except Exception as e:
                    shiprocket_error = str(e)

            # =====================================================
            # 16. FINAL RESPONSE
            # =====================================================

            response_data = {

                "status": True,

                "message": (
                    "Payment successful. "
                    "Company registration completed."
                ),

                "payment_id": payment_id,

                "company_id": company.id,

                "order_id": order_id,

                "payment_status": (
                    company.payment_status
                ),

                "company_amount": str(
                    company_amount
                ),

                # =============================================
                # MARKETING PARTNER
                # =============================================

                "marketing_partner": {

                    "found": bool(
                        marketing_partner
                    ),

                    "name": (
                        marketing_partner.full_name
                        if marketing_partner
                        else None
                    ),

                    "commission_percentage": str(
                        company_commission_percentage
                    ),

                    "commission_amount": str(
                        company_commission_amount
                    )
                },

                "shiprocket_pickup": (
                    shiprocket_result
                )
            }

            if shiprocket_error:

                response_data[
                    "shiprocket_error"
                ] = shiprocket_error

            return Response(
                response_data,
                status=status.HTTP_200_OK
            )

        # =========================================================
        # GLOBAL EXCEPTION
        # =========================================================

        except Exception as e:

            import traceback

            traceback.print_exc()

            return Response(
                {
                    "status": False,
                    "message": "Something went wrong",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
# class VerifyCompanyPaymentAPIView(APIView):

#     authentication_classes = [JWTAuthentication]
#     permission_classes = [IsAuthenticated]

#     def post(self, request):

#         try:

#             # =====================================================
#             # 1. REQUEST DATA
#             # =====================================================

#             payment_id = request.data.get("payment_id")
#             order_id = request.data.get("order_id")
#             signature = request.data.get("signature")
#             company_id = request.data.get("company_id")

#             if not payment_id:
#                 return Response(
#                     {
#                         "status": False,
#                         "message": "payment_id is required"
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             if not order_id:
#                 return Response(
#                     {
#                         "status": False,
#                         "message": "order_id is required"
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             if not signature:
#                 return Response(
#                     {
#                         "status": False,
#                         "message": "signature is required"
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             if not company_id:
#                 return Response(
#                     {
#                         "status": False,
#                         "message": "company_id is required"
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             # =====================================================
#             # 2. GET COMPANY
#             # =====================================================

#             try:

#                 company = Company.objects.get(
#                     id=company_id,
#                     order_id=order_id
#                 )

#             except Company.DoesNotExist:

#                 return Response(
#                     {
#                         "status": False,
#                         "message": "Company not found for this payment order",
#                         "company_id": company_id,
#                         "order_id": order_id
#                     },
#                     status=status.HTTP_404_NOT_FOUND
#                 )

#             # =====================================================
#             # 3. SECURITY CHECK
#             # =====================================================

#             if company.user_id != request.user.id:

#                 return Response(
#                     {
#                         "status": False,
#                         "message": "You do not have permission for this company"
#                     },
#                     status=status.HTTP_403_FORBIDDEN
#                 )

#             # =====================================================
#             # 4. ALREADY PAID
#             # =====================================================

#             if company.payment_status == "paid":

#                 return Response(
#                     {
#                         "status": True,
#                         "message": "Payment already verified",
#                         "company_id": company.id,
#                         "payment_id": company.payment_id,
#                         "payment_status": company.payment_status
#                     },
#                     status=status.HTTP_200_OK
#                 )

#             # =====================================================
#             # 5. RAZORPAY CLIENT
#             # =====================================================

#             client = Client(
#                 auth=(
#                     settings.RAZORPAY_KEY_ID,
#                     settings.RAZORPAY_KEY_SECRET
#                 )
#             )

#             # =====================================================
#             # 6. VERIFY RAZORPAY SIGNATURE
#             # =====================================================

#             try:

#                 client.utility.verify_payment_signature(
#                     {
#                         "razorpay_order_id": order_id,
#                         "razorpay_payment_id": payment_id,
#                         "razorpay_signature": signature
#                     }
#                 )

#             except Exception as e:

#                 return Response(
#                     {
#                         "status": False,
#                         "message": "Payment signature verification failed",
#                         "error": str(e)
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             # =====================================================
#             # 7. FETCH RAZORPAY ORDER
#             # =====================================================

#             try:

#                 razorpay_order = client.order.fetch(order_id)

#             except Exception as e:

#                 return Response(
#                     {
#                         "status": False,
#                         "message": "Unable to fetch Razorpay order",
#                         "error": str(e)
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             # =====================================================
#             # 8. GET RAZORPAY AMOUNT
#             # =====================================================

#             razorpay_amount = razorpay_order.get("amount")

#             if razorpay_amount is None:

#                 return Response(
#                     {
#                         "status": False,
#                         "message": "Amount not found in Razorpay order"
#                     },
#                     status=status.HTTP_400_BAD_REQUEST
#                 )

#             company_amount = (
#                 Decimal(str(razorpay_amount))
#                 / Decimal("100")
#             ).quantize(
#                 Decimal("0.01")
#             )

#             # =====================================================
#             # 9. UPDATE COMPANY PAYMENT
#             # =====================================================

#             with transaction.atomic():

#                 company.payment_id = payment_id
#                 company.payment_status = "paid"

#                 company.save(
#                     update_fields=[
#                         "payment_id",
#                         "payment_status"
#                     ]
#                 )

#             # =====================================================
#             # 10. CREATE SHIPROCKET PICKUP LOCATION
#             # =====================================================

#             shiprocket_result = None
#             shiprocket_error = None

#             try:

#                 shiprocket_result = (
#                     create_company_pickup_location(company)
#                 )

#             except Exception as e:

#                 shiprocket_error = str(e)

#             # =====================================================
#             # 11. FINAL RESPONSE
#             # =====================================================

#             response_data = {
#                 "status": True,
#                 "message": (
#                     "Payment successful. "
#                     "Company registration completed."
#                 ),
#                 "payment_id": payment_id,
#                 "company_id": company.id,
#                 "order_id": order_id,
#                 "payment_status": company.payment_status,
#                 "company_amount": str(company_amount),
#                 "shiprocket_pickup": shiprocket_result
#             }

#             if shiprocket_error:

#                 response_data["shiprocket_error"] = shiprocket_error

#             return Response(
#                 response_data,
#                 status=status.HTTP_200_OK
#             )

#         # =========================================================
#         # GLOBAL EXCEPTION
#         # =========================================================

#         except Exception as e:

#             import traceback

#             traceback.print_exc()

#             return Response(
#                 {
#                     "status": False,
#                     "message": "Something went wrong",
#                     "error": str(e)
#                 },
#                 status=status.HTTP_500_INTERNAL_SERVER_ERROR
#             )            
            
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from .models import Company
from rest_framework.permissions import IsAuthenticated
from .serializers import CompanySerializer
from .s3_upload import upload_file_to_s3, delete_file_from_s3

class CompanyUpdateAPIView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
 
    def post(self, request):
        company_id = request.data.get("company_id") or request.data.get("id")
        if not company_id:
            return Response({
                "status": False,
                "message": "Company ID is required"
            }, status=400)
 
        try:
            company = Company.objects.get(id=company_id)
        except Company.DoesNotExist:
            return Response({
                "status": False,
                "message": "Company not found"
            }, status=404)
 
        if company.user != request.user:
            return Response({
                "status": False,
                "message": "You do not have permission to update this company"
            }, status=403)
 
        serializer = CompanySerializer(company, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response({
                "status": False,
                "errors": serializer.errors
            }, status=400)

        pickup_fields = (
            "name", "owner_name", "email", "phone_number", "address",
            "village", "taluka", "district", "state", "pincode",
            "latitude", "longitude",
        )
        old_pickup_values = {
            field: getattr(company, field) for field in pickup_fields
        }
        address_fields = ("address", "village", "taluka", "district", "state", "pincode")
        address_changed = any(
            old_pickup_values[field] != serializer.validated_data.get(field, old_pickup_values[field])
            for field in address_fields
        )
        if address_changed and (
            request.data.get("latitude") in (None, "")
            or request.data.get("longitude") in (None, "")
        ):
            return Response({
                "status": False,
                "message": "When changing the pickup address, send the new map latitude and longitude too.",
                "required_fields": ["latitude", "longitude"],
            }, status=400)
 
        pickup_details_changed = any(
            old_pickup_values[field] != serializer.validated_data.get(field, old_pickup_values[field])
            for field in pickup_fields
        )
        pickup_details_submitted = any(field in request.data for field in pickup_fields)
        pickup_result = None
        if pickup_details_submitted and (pickup_details_changed or not company.pickup_location):
            try:
                # Validate the proposed company details against the same
                # Shiprocket nickname before saving them locally. If Shiprocket
                # still has the old address, leave the company unchanged and
                # ask the user to edit/OTP-verify that existing record first.
                candidate = Company.objects.get(pk=company.pk)
                for field in pickup_fields:
                    if field in serializer.validated_data:
                        setattr(candidate, field, serializer.validated_data[field])
                pickup_result = create_company_pickup_location(candidate)
                if not pickup_result.get("pickup_location"):
                    raise Exception("Shiprocket did not return a pickup location code.")
            except Exception as exc:
                return Response({
                    "status": False,
                    "message": (
                        "Shiprocket could not register the updated pickup details. "
                        "Company details were not changed; correct the pickup data and retry."
                    ),
                    "company_updated": False,
                    "company_id": company.id,
                    "error": str(exc),
                }, status=502)

        company = serializer.save()
        if pickup_result:
            company.pickup_location = pickup_result["pickup_location"]
            company.save(update_fields=["pickup_location"])
 
        logo = request.FILES.get("logo")
        if logo:
            if company.logo_s3_key:
                delete_file_from_s3(company.logo_s3_key)
 
            logo_key = upload_file_to_s3(logo, "company/logo")
            company.logo_s3_key = logo_key
            company.save()
 
        delete_ids = request.data.get("delete_image_ids")
        if delete_ids:
            try:
                delete_ids = json.loads(delete_ids)
            except:
                return Response({
                    "status": False,
                    "message": "Invalid delete_image_ids format"
                }, status=400)
 
            images = CompanyImage.objects.filter(
                id__in=delete_ids,
                company=company
            )
 
            for img in images:
                delete_file_from_s3(img.image_s3_key)
                img.delete()
 
        images = request.FILES.getlist("images")
        for image in images:
            image_key = upload_file_to_s3(image, "company/images")
            CompanyImage.objects.create(
                company=company,
                image_s3_key=image_key
            )
 
        # 🔹 Response
        company.refresh_from_db()
        company = Company.objects.prefetch_related("images").get(id=company.id)
 
        response_serializer = CompanySerializer(company, context={"request": request})
 
        return Response({
            "status": True,
            "message": "Company updated successfully",
            "pickup_location": company.pickup_location,
            "shiprocket_pickup_verification": _pickup_verification_status(pickup_result),
            "data": response_serializer.data
        }, status=200)



class CompanyListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user

        # If superuser/admin, return all companies
        if user.is_staff:
            companies = Company.objects.all().order_by('-created_at')
        else:
            # Normal users only see their own companies
            companies = Company.objects.filter(user=user).order_by('-created_at')

        serializer = CompanySerializer(companies, many=True)

        return Response({
            "status": True,
            "message": "Companies fetched successfully",
            "data": serializer.data
        }, status=200)
        
class PaidCompanyCountAPIView(APIView):

    def post(self, request):

        count = Company.objects.filter(
            payment_status="paid"
        ).count()

        return Response({
            "status": True,
            "message": "Paid companies count fetched successfully",
            "count": count
        }, status=status.HTTP_200_OK)        

class UnpaidCompanyPendingAmountAPIView(APIView):

    def post(self, request):

        unpaid_count = Company.objects.filter(
            payment_status="pending"
        ).count()

        registration_amount = settings.COMPANY_REGISTRATION_AMOUNT

        total_pending_amount = unpaid_count * registration_amount

        return Response({
            "status": True,
            "message": "Pending company registration amount fetched successfully",
            "unpaid_company_count": unpaid_count,
            "registration_amount": registration_amount,
            "total_pending_amount": total_pending_amount
        }, status=status.HTTP_200_OK)  

class CompanyRetrieveAPIView(APIView):

    def post(self, request):

        company_id = request.data.get("company_id")

        if not company_id:
            return Response({
                "status": False,
                "message": "company_id is required"
            }, status=400)

        try:
            company = Company.objects.prefetch_related("images").get(id=company_id)

        except Company.DoesNotExist:
            return Response({
                "status": False,
                "message": "Company not found"
            }, status=404)

        serializer = CompanySerializer(
            company,
            context={"request": request}
        )

        return Response({
            "status": True,
            "message": "Company fetched successfully",
            "data": serializer.data
        }, status=200)
        
class CompanycountListAPIView(APIView):

    def post(self, request):

        # Without login, return all companies
        companies = Company.objects.all()

        serializer = CompanySerializer(companies, many=True)

        return Response({
            "status": True,
            "message": "Companies fetched successfully",
            "total": companies.count(),
            # "data": serializer.data
        }, status=200)
        
class UserCompanycountListAPIView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        # 🔹 Get only logged-in user's companies
        companies = Company.objects.filter(user=request.user, is_active=True)

        serializer = CompanySerializer(companies, many=True)

        return Response({
            "status": True,
            "message": "User companies fetched successfully",
            "total": companies.count(),
            "data": serializer.data
        }, status=status.HTTP_200_OK)        

class CompanyallListAPIView(APIView):

    def post(self, request):

        companies = Company.objects.all()

        serializer = CompanySerializer(companies, many=True)

        return Response({
            "status": True,
            "message": "Companies fetched successfully",
            "data": serializer.data
        }, status=200)


class CompanynameListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user

        # Admin / Staff
        if user.is_staff:
            companies = Company.objects.filter(
                is_active=True,
                payment_status="paid"
            ).order_by('-created_at')

        # Normal User
        else:
            companies = Company.objects.filter(
                user=user,
                is_active=True,
                payment_status="paid"
            ).order_by('-created_at')

        serializer = CompanynameSerializer(companies, many=True)

        return Response({
            "status": True,
            "message": "Active companies fetched successfully",
            "data": serializer.data
        }, status=200)


# Soft Delete CompanyAPIView
class SoftDeleteCompanyAPIView(APIView):
    def post(self, request):
        company_id = request.data.get("company_id")
        try:
            company = Company.objects.get(
                id=company_id,
                is_active=True
            )
        except Company.DoesNotExist:
            return Response(
                {"error": "Company not found or already deleted"},
                status=404
            )
        company.is_active = False
        company.save()
        return Response({"message": "Company soft deleted successfully"})


# Restore CompanyAPIView
class RestoreCompanyAPIView(APIView):
    def post(self, request):
        company_id = request.data.get("company_id")
        try:
            company = Company.objects.get(
                id=company_id,
                is_active=False
            )
        except Company.DoesNotExist:
            return Response(
                {"error": "Company not found or already active"},
                status=404
            )
        company.is_active = True
        company.save()
        return Response({"message": "Company restored successfully"})
    




class FirstFiveCompaniesAPIView(APIView):

    def post(self, request):

        companies = Company.objects.order_by('-id')[:5]

        serializer = CompanyListSerializer(companies, many=True)

        return Response({
            "status": True,
            "message": "Latest 5 companies fetched successfully",
            "data": serializer.data
        }, status=status.HTTP_200_OK)    
    


class OwnerNameListView(APIView):

    def post(self, request):

        owners = Company.objects.all() \
                                .exclude(owner_name__isnull=True) \
                                .exclude(owner_name="") \
                                .values_list('owner_name', flat=True)

        return Response({
            "status": "success",
            "data": list(owners)
        })
    





class CompanyProductListView(APIView):

    def post(self, request):

        try:
            company_id = request.data.get("company_id")

            if not company_id:
                return Response(
                    {
                        "status": "error",
                        "message": "company_id is required"
                    },
                    status=400
                )

            products = Product.objects.filter(
                company_id=company_id,
                status="approved",
                is_active=True
            )

            data = products.values(
                "id",
                "thumbnail_s3_key",
                "name",
                "price",
                "final_price",
                "stock_quantity",
                "status"
            )

            return Response(
                {
                    "status": "success",
                    "data": list(data)
                },
                status=200
            )

        except Exception as e:
            return Response(
                {
                    "status": "error",
                    "message": "Something went wrong",
                    "error": str(e)
                },
                status=500
            )
        
from django.db.models import Sum, F
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

class CompanyStockAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):

        company = request.user.companies.first()

        if not company:
            return Response({
                "status": False,
                "message": "Company not found"
            }, status=404)

        products = Product.objects.filter(company=company)

        result = []

        for product in products:

            sold_qty = OrderItem.objects.filter(
                product=product,
                order__company=company
            ).aggregate(total=Sum("quantity"))["total"] or 0

            remaining_stock = product.stock_quantity - sold_qty

            result.append({
                "product_id": product.id,
                "product_name": product.name,
                "stock_quantity": product.stock_quantity,
                "sold_quantity": sold_qty,
                "remaining_stock": max(0, remaining_stock),
                "company_name": company.name
            })

        return Response({
            "status": True,
            "company": company.name,
            "products": result
        })        
        
class LowStockProductsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):

        company = request.user.companies.first()

        if not company:
            return Response({
                "status": False,
                "message": "Company not found"
            }, status=404)

        products = Product.objects.filter(
            company=company,
            stock_quantity__lte=10
        ).values(
            "id",
            "name",
            "stock_quantity",
            "thumbnail_s3_key",
            "price",
            "final_price"
        )

        return Response({
            "status": True,
            "message": "Low stock products",
            "count": products.count(),
            "products": list(products)
        })    
            



from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import suppliers
from .serializers import SupplierSerializer

class SupplierCreateAPIView(APIView):
    def post(self, request):
        serializer = SupplierSerializer(data=request.data)

        if serializer.is_valid():
            supplier = serializer.save()
            return Response({
                "msg": "Supplier created successfully",
                "status": "success",
                "data": SupplierSerializer(supplier).data
            }, status=status.HTTP_201_CREATED)

        return Response({
            "msg": "Validation error",
            "status": "error",
            "data": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)   
        
        
             
        
class SupplierUpdateAPIView(APIView):

    def post(self, request):
        supplier_id = request.data.get('id')

        if not supplier_id:
            return Response({
                "msg": "ID is required",
                "status": "error",
                "data": {}
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            instance = suppliers.objects.get(id=supplier_id)
        except suppliers.DoesNotExist:
            return Response({
                "msg": "Supplier not found",
                "status": "error",
                "data": {}
            }, status=status.HTTP_404_NOT_FOUND)

        serializer = SupplierSerializer(instance, data=request.data, partial=True)

        if serializer.is_valid():
            serializer.save()
            return Response({
                "msg": "Supplier updated successfully",
                "status": "success",
                "data": serializer.data
            }, status=status.HTTP_200_OK)

        return Response({
            "msg": "Validation error",
            "status": "error",
            "data": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)

class SupplierDeleteAPIView(APIView):

    def post(self, request):
        supplier_id = request.data.get('id')

        if not supplier_id:
            return Response({
                "msg": "ID is required",
                "status": "error",
                "data": {}
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            instance = suppliers.objects.get(id=supplier_id)
        except suppliers.DoesNotExist:
            return Response({
                "msg": "Supplier not found",
                "status": "error",
                "data": {}
            }, status=status.HTTP_404_NOT_FOUND)

        instance.delete()

        return Response({
            "msg": "Supplier deleted successfully",
            "status": "success",
            "data": {}
        }, status=status.HTTP_200_OK)  
              
        
class SupplierListAPIView(APIView):

    def post(self, request):
        company_id = request.data.get("company")

        if not company_id:
            return Response({
                "msg": "Company ID is required",
                "status": "error",
                "data": []
            }, status=status.HTTP_400_BAD_REQUEST)

        queryset = suppliers.objects.filter(company_id=company_id).order_by('-id')
        serializer = SupplierSerializer(queryset, many=True)

        return Response({
            "msg": "Suppliers retrieved successfully",
            "status": "success",
            "data": serializer.data
        }, status=status.HTTP_200_OK)
