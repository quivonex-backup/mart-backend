import json
import traceback

from django.db import transaction
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework_simplejwt.authentication import JWTAuthentication
from admin_profile.permissions import IsAdminOrSupport, IsPlatformAdmin
from enquiry.access import can_access_company, can_access_partner
from django.conf import settings
from django.http import HttpResponse

from django.db import IntegrityError, transaction
from rest_framework.exceptions import ValidationError

from agreement.models import CompanyAgreement, MarketingPartnerAgreement
from agreement.serializers import (
    CompanyAgreementCreateSerializer,
    MarketingPartnerAgreementCreateSerializer,
    CompanyAgreementSignSerializer,
    MarketingPartnerAgreementSignSerializer,
)
from agreement.s3_upload import upload_file_to_s3
from agreement.pdf import (
    render_company_agreement,
    render_sample_company_agreement,
    render_partner_agreement,
    render_sample_partner_agreement,
)


# =====================================================================
# ============  COMPANY AGREEMENT — 1. CREATE  ========================
# =====================================================================
class CompanyAgreementCreateAPIView(APIView):
    # Approvals / status changes: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        try:
            agreement_products = request.data.get('agreement_products')
            if agreement_products is None:
                return Response(
                    {"success": False, "message": "Validation failed.",
                     "errors": {"agreement_products": ["This field is required."]}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if isinstance(agreement_products, str):
                try:
                    agreement_products = json.loads(agreement_products)
                except json.JSONDecodeError:
                    return Response(
                        {"success": False, "message": "Validation failed.",
                         "errors": {"agreement_products": ["Invalid JSON format."]}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            if isinstance(agreement_products, dict):
                agreement_products = [agreement_products]
            if not agreement_products:
                return Response(
                    {"success": False, "message": "Validation failed.",
                     "errors": {"agreement_products": ["At least one product is required."]}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            qnx_mart_sign = request.FILES.get('qnx_mart_sign_s3_key')
            company_sign = request.FILES.get('company_sign_s3_key')
            qnx_mart_picture = request.FILES.get('qnx_mart_picture_s3_key')
            company_picture = request.FILES.get('company_picture_s3_key')
            uploaded_agreement_pdf = request.FILES.get('uploaded_agreement_pdf_s3_key')

            data = {}
            normal_fields = [
                'agreement_number', 'company', 'agreement_role',
                'agreement_start_date', 'agreement_end_date',
                'company_owner_name', 'company_address',
                'seller_adhar_number', 'owner_adhar_number',
                'seller_pan_number', 'owner_pan_number',
                'additional_points', 'qnx_mart_representative', 'remarks',
            ]
            for field in normal_fields:
                value = request.data.get(field)
                if value is not None:
                    data[field] = value
            data['agreement_products'] = agreement_products

            uploaded_files = {}

            if qnx_mart_sign:
                result = upload_file_to_s3(qnx_mart_sign, folder="agreements/qnx_mart_sign")
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload QNX Mart signature."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['qnx_mart_sign_s3_key'] = result['key']
                uploaded_files['qnx_mart_sign'] = result

            if company_sign:
                result = upload_file_to_s3(company_sign, folder="agreements/company_sign")
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload company signature."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['company_sign_s3_key'] = result['key']
                uploaded_files['company_sign'] = result

            if qnx_mart_picture:
                result = upload_file_to_s3(qnx_mart_picture, folder="agreements/qnx_mart_picture")
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload QNX Mart picture."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['qnx_mart_picture_s3_key'] = result['key']
                uploaded_files['qnx_mart_picture'] = result

            if company_picture:
                result = upload_file_to_s3(company_picture, folder="agreements/company_picture")
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload company picture."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['company_picture_s3_key'] = result['key']
                uploaded_files['company_picture'] = result

            if uploaded_agreement_pdf:
                result = upload_file_to_s3(uploaded_agreement_pdf, folder="agreements/pdf")
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload agreement PDF."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['uploaded_agreement_pdf_s3_key'] = result['key']
                uploaded_files['uploaded_agreement_pdf'] = result

            serializer = CompanyAgreementCreateSerializer(data=data)
            if not serializer.is_valid():
                return Response(
                    {"success": False, "message": "Validation failed.", "errors": serializer.errors},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                with transaction.atomic():
                    agreement = serializer.save(
                        created_by=(
                            request.user
                            if request.user.is_authenticated
                            else None
                        )
                    )
            
            except ValidationError as e:
                return Response(
                    {
                        "success": False,
                        "message": "Validation failed.",
                        "errors": e.detail,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            
            except IntegrityError as e:
                traceback.print_exc()
            
                return Response(
                    {
                        "success": False,
                        "message": "Agreement product conflict.",
                        "errors": {
                            "agreement_products": [str(e)]
                        }
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            agreement_products_qs = agreement.agreement_products.select_related('product').all()
            products_data = [
                {
                    "product_id": item.product_id,
                    "product_name": item.product.name,
                    "profit_percentage": item.profit_percentage,
                    "is_active": item.is_active,
                }
                for item in agreement_products_qs
            ]

            return Response(
                {
                    "success": True,
                    "message": "Company agreement created successfully.",
                    "data": {
                        "agreement_id": agreement.id,
                        "agreement_number": agreement.agreement_number,
                        "company_id": agreement.company_id,
                        "agreement_role": agreement.agreement_role,
                        "agreement_start_date": agreement.agreement_start_date,
                        "agreement_end_date": agreement.agreement_end_date,
                        "status": agreement.status,
                        "agreement_stage": agreement.agreement_stage,
                        "created_by": agreement.created_by_id,
                        "qnx_mart_sign_s3_key": agreement.qnx_mart_sign_s3_key,
                        "company_sign_s3_key": agreement.company_sign_s3_key,
                        "qnx_mart_picture_s3_key": agreement.qnx_mart_picture_s3_key,
                        "company_picture_s3_key": agreement.company_picture_s3_key,
                        "uploaded_agreement_pdf_s3_key": agreement.uploaded_agreement_pdf_s3_key,
                        "products": products_data,
                        "uploaded_files": uploaded_files,
                    },
                },
                status=status.HTTP_201_CREATED,
            )

        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to create company agreement.", "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  COMPANY AGREEMENT — 2. ADMIN LIST  ====================
# =====================================================================
class CompanyAgreementListAPIView(APIView):
    # All agreements: admins only (companies/partners use the My... endpoints).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminOrSupport]

    def post(self, request):
        try:
            agreements = (
                CompanyAgreement.objects
                .select_related('company', 'created_by', 'approved_by')
                .prefetch_related('agreement_products__product')
                .order_by('-created_at')
            )

            def s3_url(key):
                if not key:
                    return None
                return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"

            data = []
            for agreement in agreements:
                products_data = [
                    {
                        "product_id": item.product_id,
                        "product_name": item.product.name,
                        "profit_percentage": item.profit_percentage,
                        "is_active": item.is_active,
                    }
                    for item in agreement.agreement_products.all()
                ]
                data.append({
                    "agreement_id": agreement.id,
                    "agreement_number": agreement.agreement_number,
                    "company_id": agreement.company_id,
                    "company_name": getattr(agreement.company, 'name', None),
                    "agreement_role": agreement.agreement_role,
                    "agreement_start_date": agreement.agreement_start_date,
                    "agreement_end_date": agreement.agreement_end_date,
                    "company_owner_name": agreement.company_owner_name,
                    "company_address": agreement.company_address,
                    "seller_adhar_number": agreement.seller_adhar_number,
                    "owner_adhar_number": agreement.owner_adhar_number,
                    "seller_pan_number": agreement.seller_pan_number,
                    "owner_pan_number": agreement.owner_pan_number,
                    "additional_points": agreement.additional_points,
                    "qnx_mart_representative": agreement.qnx_mart_representative,
                    "qnx_mart_sign_url": s3_url(agreement.qnx_mart_sign_s3_key),
                    "company_sign_url": s3_url(agreement.company_sign_s3_key),
                    "qnx_mart_picture_url": s3_url(agreement.qnx_mart_picture_s3_key),
                    "company_picture_url": s3_url(agreement.company_picture_s3_key),
                    "uploaded_agreement_pdf_url": s3_url(agreement.uploaded_agreement_pdf_s3_key),
                    "remarks": agreement.remarks,
                    "status": agreement.status,
                    "agreement_stage": agreement.agreement_stage,
                    "created_by": agreement.created_by_id,
                    "approved_by": agreement.approved_by_id,
                    "approved_at": agreement.approved_at,
                    "company_signed_at": agreement.company_signed_at,
                    "rejection_reason": agreement.rejection_reason,
                    "created_at": agreement.created_at,
                    "updated_at": agreement.updated_at,
                    "products": products_data,
                })

            return Response(
                {"success": True, "message": "Company agreements fetched successfully.",
                 "count": len(data), "data": data},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to fetch company agreements.", "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  COMPANY AGREEMENT — 3. COMPANY SIGN / REJECT  =========
# =====================================================================
class CompanySignAgreementAPIView(APIView):
    """
    POST /agreement/company-agreement/company-sign/
    Multipart (to sign): agreement_id + company_sign_s3_key
    JSON (to reject):    {"agreement_id": N, "rejection_reason": "..."}
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        serializer = CompanyAgreementSignSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"success": False, "message": "Validation failed.",
                 "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data

        try:
            agreement = (
                CompanyAgreement.objects
                .select_related('company')
                .get(id=data['agreement_id'])
            )
        except CompanyAgreement.DoesNotExist:
            return Response(
                {"success": False, "message": "Agreement not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if agreement.company.user_id != request.user.id:
            return Response(
                {"success": False, "message": "Not authorised."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if agreement.agreement_stage != "draft":
            return Response(
                {"success": False,
                 "message": f"Agreement is in '{agreement.agreement_stage}' stage "
                            f"and cannot be acted on. Only 'draft' agreements can be "
                            f"signed or rejected by the company."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = (data.get('rejection_reason') or '').strip()

        # ---------- REJECT ----------
        if reason:
            agreement.agreement_stage = "rejected"
            agreement.status = "rejected"
            agreement.rejection_reason = reason
            agreement.company_signed_at = timezone.now()
            agreement.save(update_fields=[
                "agreement_stage", "status", "rejection_reason",
                "company_signed_at", "updated_at",
            ])
            return Response(
                {"success": True, "message": "Agreement rejected by company.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "rejection_reason": agreement.rejection_reason,
                 }},
                status=status.HTTP_200_OK,
            )

        # ---------- SIGN ----------
        sign_result = upload_file_to_s3(
            data['company_sign_s3_key'], folder="agreements/company_sign"
        )
        if not sign_result:
            return Response(
                {"success": False, "message": "Failed to upload signature."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        agreement.company_sign_s3_key = sign_result['key']

        agreement.agreement_stage = "signed_by_company"
        agreement.company_signed_at = timezone.now()

        agreement.save(update_fields=[
            "company_sign_s3_key",
            "agreement_stage",
            "company_signed_at",
            "updated_at",
        ])

        return Response(
            {"success": True, "message": "Agreement signed by company. Awaiting admin.",
             "data": {
                 "agreement_id": agreement.id,
                 "agreement_number": agreement.agreement_number,
                 "status": agreement.status,
                 "agreement_stage": agreement.agreement_stage,
                 "company_signed_at": agreement.company_signed_at,
                 "seller_adhar_number": agreement.seller_adhar_number,
                 "seller_pan_number": agreement.seller_pan_number,
                 "company_sign_url": (
                     f"https://{settings.AWS_STORAGE_BUCKET_NAME}"
                     f".s3.amazonaws.com/{agreement.company_sign_s3_key}"
                 ),
             }},
            status=status.HTTP_200_OK,
        )


# =====================================================================
# ============  COMPANY AGREEMENT — 4. ADMIN APPROVE / REJECT  ========
# =====================================================================
class CompanyAgreementStatusAPIView(APIView):
    # Approvals / status changes: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        try:
            agreement_id = request.data.get("agreement_id")
            action = request.data.get("status")
            rejection_reason = request.data.get("rejection_reason")

            if not agreement_id:
                return Response(
                    {"success": False, "message": "agreement_id is required."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if action not in ["approved", "rejected"]:
                return Response(
                    {"success": False,
                     "message": "status must be either 'approved' or 'rejected'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if action == "rejected" and not rejection_reason:
                return Response(
                    {"success": False,
                     "message": "rejection_reason is required when rejecting agreement."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                agreement = CompanyAgreement.objects.get(id=agreement_id)
            except CompanyAgreement.DoesNotExist:
                return Response(
                    {"success": False, "message": "Company Agreement not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if agreement.status == "approved" and action == "approved":
                return Response(
                    {"success": False, "message": "Company Agreement is already approved."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if agreement.status == "rejected" and action == "rejected":
                return Response(
                    {"success": False, "message": "Company Agreement is already rejected.",
                     "data": {"agreement_id": agreement.id, "status": agreement.status,
                              "rejection_reason": agreement.rejection_reason}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # admin can only approve after company signed
            if action == "approved" and agreement.agreement_stage != "signed_by_company":
                return Response(
                    {"success": False,
                     "message": "Cannot approve: agreement is not yet signed by company. "
                                f"Current stage: {agreement.agreement_stage}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if action == "approved":
                agreement.status = "approved"
                agreement.agreement_stage = "finalized"
                agreement.approved_by = request.user if request.user.is_authenticated else None
                agreement.approved_at = timezone.now()
                agreement.rejection_reason = None
                agreement.save(update_fields=[
                    "status", "agreement_stage", "approved_by",
                    "approved_at", "rejection_reason", "updated_at",
                ])
                return Response(
                    {"success": True, "message": "Company Agreement approved successfully.",
                     "data": {
                         "agreement_id": agreement.id,
                         "agreement_number": agreement.agreement_number,
                         "company_id": agreement.company_id,
                         "status": agreement.status,
                         "agreement_stage": agreement.agreement_stage,
                         "approved_by": agreement.approved_by_id,
                         "approved_at": agreement.approved_at,
                     }},
                    status=status.HTTP_200_OK,
                )

            # reject
            agreement.status = "rejected"
            agreement.agreement_stage = "rejected"
            agreement.rejection_reason = rejection_reason
            agreement.approved_by = None
            agreement.approved_at = None
            agreement.save(update_fields=[
                "status", "agreement_stage", "rejection_reason",
                "approved_by", "approved_at", "updated_at",
            ])
            return Response(
                {"success": True, "message": "Company Agreement rejected successfully.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "company_id": agreement.company_id,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "rejection_reason": agreement.rejection_reason,
                 }},
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to update Company Agreement status.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  COMPANY AGREEMENT — 5. MY APPROVED (existing)  ========
# =====================================================================
class MyCompanyApprovedAgreementAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            agreements = (
                CompanyAgreement.objects
                .select_related("company")
                .prefetch_related("agreement_products__product")
                .filter(company__user=request.user, status="approved")
                .order_by("-approved_at")
            )

            def s3_url(key):
                if not key:
                    return None
                return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"

            data = []
            for agreement in agreements:
                products = [
                    {
                        "product_id": ap.product_id,
                        "product_name": ap.product.name if ap.product else None,
                        "profit_percentage": (
                            str(ap.profit_percentage)
                            if ap.profit_percentage is not None else None
                        ),
                        "is_active": ap.is_active,
                    }
                    for ap in agreement.agreement_products.all()
                ]
                data.append({
                    "agreement_id": agreement.id,
                    "agreement_number": agreement.agreement_number,
                    "company_id": agreement.company_id,
                    "company_name": agreement.company.name if agreement.company else None,
                    "agreement_role": agreement.agreement_role,
                    "agreement_start_date": agreement.agreement_start_date,
                    "agreement_end_date": agreement.agreement_end_date,
                    "company_owner_name": agreement.company_owner_name,
                    "company_address": agreement.company_address,
                    "seller_adhar_number": agreement.seller_adhar_number,
                    "owner_adhar_number": agreement.owner_adhar_number,
                    "seller_pan_number": agreement.seller_pan_number,
                    "owner_pan_number": agreement.owner_pan_number,
                    "additional_points": agreement.additional_points,
                    "qnx_mart_representative": agreement.qnx_mart_representative,
                    "qnx_mart_sign_url": s3_url(agreement.qnx_mart_sign_s3_key),
                    "company_sign_url": s3_url(agreement.company_sign_s3_key),
                    "qnx_mart_picture_url": s3_url(agreement.qnx_mart_picture_s3_key),
                    "company_picture_url": s3_url(agreement.company_picture_s3_key),
                    "uploaded_agreement_pdf_url": s3_url(agreement.uploaded_agreement_pdf_s3_key),
                    "remarks": agreement.remarks,
                    "status": agreement.status,
                    "agreement_stage": agreement.agreement_stage,
                    "approved_by": agreement.approved_by_id,
                    "approved_at": agreement.approved_at,
                    "created_at": agreement.created_at,
                    "updated_at": agreement.updated_at,
                    "products": products,
                })

            return Response(
                {"success": True,
                 "message": "Approved company agreements fetched successfully.",
                 "count": len(data), "data": data},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to fetch company agreements.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  COMPANY AGREEMENT — 6. MY LIST (any stage)  ===========
# =====================================================================
class MyCompanyAgreementListAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            agreements = (
                CompanyAgreement.objects
                .select_related("company")
                .prefetch_related("agreement_products__product")
                .filter(company__user=request.user)
                .order_by("-created_at")
            )

            def s3_url(key):
                if not key:
                    return None
                return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"

            data = []
            for a in agreements:
                products = [
                    {
                        "product_id": ap.product_id,
                        "product_name": ap.product.name if ap.product else None,
                        "profit_percentage": (
                            float(ap.profit_percentage)
                            if ap.profit_percentage is not None else None
                        ),
                        "is_active": ap.is_active,
                    }
                    for ap in a.agreement_products.all()
                ]

                data.append({
                    "agreement_id": a.id,
                    "agreement_number": a.agreement_number,
                    "company_id": a.company_id,
                    "company_name": a.company.name if a.company else None,
                    "company_owner_name": a.company_owner_name,
                    "company_address": a.company_address,
                    "seller_adhar_number": a.seller_adhar_number,
                    "owner_adhar_number": a.owner_adhar_number,
                    "seller_pan_number": a.seller_pan_number,
                    "owner_pan_number": a.owner_pan_number,
                    "agreement_start_date": a.agreement_start_date,
                    "agreement_end_date": a.agreement_end_date,
                    "status": a.status,
                    "agreement_stage": a.agreement_stage,
                    "company_signed_at": a.company_signed_at,
                    "approved_at": a.approved_at,
                    "rejection_reason": a.rejection_reason,
                    "qnx_mart_representative": a.qnx_mart_representative,
                    "additional_points": a.additional_points,
                    "created_at": a.created_at,
                    "product_count": len(products),
                    "products": products,
                })
            return Response(
                {"success": True, "message": "My agreements fetched successfully.",
                 "count": len(data), "data": data},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to fetch agreements.", "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  COMPANY AGREEMENT — 7. DOWNLOAD  ======================
# =====================================================================
class CompanyAgreementDownloadAPIView(APIView):
    # That agreement's company/partner login or an admin (checked in post).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        agreement_id = request.data.get("agreement_id")
        if not agreement_id:
            return Response(
                {"success": False, "message": "Validation failed.",
                 "errors": {"agreement_id": ["This field is required."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            agreement = (
                CompanyAgreement.objects
                .select_related("company")
                .prefetch_related("agreement_products__product")
                .get(id=agreement_id)
            )
        except CompanyAgreement.DoesNotExist:
            return Response(
                {"success": False, "message": "Agreement not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not can_access_company(request.user, agreement.company):
            return Response(
                {"success": False, "message": "You are not allowed to download this agreement."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            pdf, digest = render_company_agreement(agreement)
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to generate PDF.", "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'inline; filename="agreement_{agreement.agreement_number}.pdf"'
        )
        resp["X-Document-Hash"] = digest
        return resp


# =====================================================================
# ============  COMPANY AGREEMENT — TERMINATE  ========================
# =====================================================================
class CompanyAgreementTerminateAPIView(APIView):
    """
    POST /agreement/company-agreement/terminate/
    Body: {"agreement_id": 42, "rejection_reason": "Both parties agreed to end early"}
    Admin only (after removing auth — open for now).
    Allowed only when agreement_stage == 'finalized'.
    """

    # Approvals / status changes: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    @transaction.atomic
    def post(self, request):
        try:
            agreement_id = request.data.get("agreement_id")
            reason = (request.data.get("rejection_reason") or "").strip()

            if not agreement_id:
                return Response(
                    {"success": False, "message": "agreement_id is required."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not reason:
                return Response(
                    {"success": False,
                     "message": "rejection_reason is required when terminating."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                agreement = CompanyAgreement.objects.get(id=agreement_id)
            except CompanyAgreement.DoesNotExist:
                return Response(
                    {"success": False, "message": "Company Agreement not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if agreement.agreement_stage == "terminated":
                return Response(
                    {"success": False,
                     "message": "Company Agreement is already terminated.",
                     "data": {
                         "agreement_id": agreement.id,
                         "status": agreement.status,
                         "agreement_stage": agreement.agreement_stage,
                         "rejection_reason": agreement.rejection_reason,
                     }},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if agreement.agreement_stage == "rejected":
                return Response(
                    {"success": False,
                     "message": "Cannot terminate a rejected agreement."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            agreement.agreement_stage = "terminated"
            agreement.status = "rejected"
            agreement.rejection_reason = reason
            agreement.save(update_fields=[
                "agreement_stage", "status", "rejection_reason", "updated_at",
            ])

            return Response(
                {"success": True,
                 "message": "Company Agreement terminated successfully.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "company_id": agreement.company_id,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "rejection_reason": agreement.rejection_reason,
                     "terminated_at": agreement.updated_at,
                 }},
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False,
                 "message": "Failed to terminate Company Agreement.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  MARKETING PARTNER — 1. CREATE  ========================
# =====================================================================
class MarketingPartnerAgreementCreateAPIView(APIView):
    # Approvals / status changes: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        try:
            marketing_partner = request.data.get('marketing_partner')
            if not marketing_partner:
                return Response(
                    {"success": False, "message": "Validation failed.",
                     "errors": {"marketing_partner": ["This field is required."]}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            qnx_mart_sign = request.FILES.get('qnx_mart_sign_s3_key')
            marketing_partner_sign = request.FILES.get('marketing_partner_sign_s3_key')
            qnx_mart_picture = request.FILES.get('qnx_mart_picture_s3_key')
            marketing_partner_picture = request.FILES.get('marketing_partner_picture_s3_key')
            uploaded_agreement_pdf = request.FILES.get('uploaded_agreement_pdf_s3_key')

            data = {}
            fields = [
                'agreement_number', 'marketing_partner', 'agreement_role',
                'agreement_start_date', 'agreement_end_date',
                'marketing_partner_name', 'marketing_partner_address',
                'company_commission_percentage', 'profit_share_percentage',
                'selling_commission_percentage',
                'additional_points', 'qnx_mart_representative', 'remarks',
            ]
            for field in fields:
                value = request.data.get(field)
                if value is not None:
                    data[field] = value

            if qnx_mart_sign:
                result = upload_file_to_s3(
                    qnx_mart_sign, folder="marketing_partner_agreements/qnx_mart_sign"
                )
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload QNX Mart signature."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['qnx_mart_sign_s3_key'] = result['key']

            if marketing_partner_sign:
                result = upload_file_to_s3(
                    marketing_partner_sign,
                    folder="marketing_partner_agreements/partner_sign",
                )
                if not result:
                    return Response(
                        {"success": False,
                         "message": "Failed to upload marketing partner signature."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['marketing_partner_sign_s3_key'] = result['key']

            if qnx_mart_picture:
                result = upload_file_to_s3(
                    qnx_mart_picture,
                    folder="marketing_partner_agreements/qnx_mart_picture",
                )
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload QNX Mart picture."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['qnx_mart_picture_s3_key'] = result['key']

            if marketing_partner_picture:
                result = upload_file_to_s3(
                    marketing_partner_picture,
                    folder="marketing_partner_agreements/partner_picture",
                )
                if not result:
                    return Response(
                        {"success": False,
                         "message": "Failed to upload marketing partner picture."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['marketing_partner_picture_s3_key'] = result['key']

            if uploaded_agreement_pdf:
                result = upload_file_to_s3(
                    uploaded_agreement_pdf,
                    folder="marketing_partner_agreements/pdf",
                )
                if not result:
                    return Response(
                        {"success": False, "message": "Failed to upload agreement PDF."},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                data['uploaded_agreement_pdf_s3_key'] = result['key']

            serializer = MarketingPartnerAgreementCreateSerializer(data=data)
            if not serializer.is_valid():
                return Response(
                    {"success": False, "message": "Validation failed.",
                     "errors": serializer.errors},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            agreement = serializer.save(created_by=request.user if request.user.is_authenticated else None)

            return Response(
                {"success": True,
                 "message": "Marketing partner agreement created successfully.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "marketing_partner_id": agreement.marketing_partner_id,
                     "agreement_role": agreement.agreement_role,
                     "agreement_start_date": agreement.agreement_start_date,
                     "agreement_end_date": agreement.agreement_end_date,
                     "marketing_partner_name": agreement.marketing_partner_name,
                     "marketing_partner_address": agreement.marketing_partner_address,
                     "company_commission_percentage":
                         agreement.company_commission_percentage,
                     "profit_share_percentage": agreement.profit_share_percentage,
                     "selling_commission_percentage":
                         agreement.selling_commission_percentage,
                     "additional_points": agreement.additional_points,
                     "qnx_mart_representative": agreement.qnx_mart_representative,
                     "remarks": agreement.remarks,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "created_by": agreement.created_by_id,
                 }},
                status=status.HTTP_201_CREATED,
            )

        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False,
                 "message": "Failed to create marketing partner agreement.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  MARKETING PARTNER — 2. ADMIN LIST  ====================
# =====================================================================
class MarketingPartnerAgreementListAPIView(APIView):
    # All agreements: admins only (companies/partners use the My... endpoints).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAdminOrSupport]

    def post(self, request):
        try:
            agreements = (
                MarketingPartnerAgreement.objects
                .select_related('marketing_partner', 'created_by', 'approved_by')
                .order_by('-created_at')
            )

            def s3_url(key):
                if not key:
                    return None
                return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"

            data = [{
                "agreement_id": a.id,
                "agreement_number": a.agreement_number,
                "marketing_partner_id": a.marketing_partner_id,
                "marketing_partner_name": a.marketing_partner_name,
                "agreement_role": a.agreement_role,
                "agreement_start_date": a.agreement_start_date,
                "agreement_end_date": a.agreement_end_date,
                "marketing_partner_address": a.marketing_partner_address,
                "adhar_number": a.adhar_number,
                "pan_number": a.pan_number,
                "company_commission_percentage": str(a.company_commission_percentage),
                "profit_share_percentage": str(a.profit_share_percentage),
                "selling_commission_percentage": str(a.selling_commission_percentage),
                "additional_points": a.additional_points,
                "qnx_mart_representative": a.qnx_mart_representative,
                "remarks": a.remarks,
                "qnx_mart_sign_url": s3_url(a.qnx_mart_sign_s3_key),
                "marketing_partner_sign_url": s3_url(a.marketing_partner_sign_s3_key),
                "qnx_mart_picture_url": s3_url(a.qnx_mart_picture_s3_key),
                "marketing_partner_picture_url": s3_url(a.marketing_partner_picture_s3_key),
                "uploaded_agreement_pdf_url": s3_url(a.uploaded_agreement_pdf_s3_key),
                "status": a.status,
                "agreement_stage": a.agreement_stage,
                "created_by": a.created_by_id,
                "approved_by": a.approved_by_id,
                "approved_at": a.approved_at,
                "partner_signed_at": a.partner_signed_at,
                "rejection_reason": a.rejection_reason,
                "created_at": a.created_at,
                "updated_at": a.updated_at,
            } for a in agreements]

            return Response(
                {"success": True,
                 "message": "Marketing Partner Agreements fetched successfully.",
                 "count": len(data), "data": data},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False,
                 "message": "Failed to fetch Marketing Partner Agreements.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  MARKETING PARTNER — 3. PARTNER SIGN / REJECT  =========
# =====================================================================
class MarketingPartnerSignAgreementAPIView(APIView):
    """
    POST /agreement/marketing-partner-agreement/partner-sign/
    Multipart (to sign): agreement_id + marketing_partner_sign_s3_key
    JSON (to reject):    {"agreement_id": N, "rejection_reason": "..."}
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        serializer = MarketingPartnerAgreementSignSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"success": False, "message": "Validation failed.",
                 "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data

        try:
            agreement = (
                MarketingPartnerAgreement.objects
                .select_related('marketing_partner')
                .get(id=data['agreement_id'])
            )
        except MarketingPartnerAgreement.DoesNotExist:
            return Response(
                {"success": False, "message": "Agreement not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if agreement.marketing_partner.user_id != request.user.id:
            return Response(
                {"success": False, "message": "Not authorised."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if agreement.agreement_stage != "draft":
            return Response(
                {"success": False,
                 "message": f"Agreement is in '{agreement.agreement_stage}' stage "
                            f"and cannot be acted on. Only 'draft' agreements can be "
                            f"signed or rejected by the partner."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = (data.get('rejection_reason') or '').strip()

        # ---------- REJECT ----------
        if reason:
            agreement.agreement_stage = "rejected"
            agreement.status = "rejected"
            agreement.rejection_reason = reason
            agreement.partner_signed_at = timezone.now()
            agreement.save(update_fields=[
                "agreement_stage", "status", "rejection_reason",
                "partner_signed_at", "updated_at",
            ])
            return Response(
                {"success": True, "message": "Agreement rejected by partner.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "rejection_reason": agreement.rejection_reason,
                 }},
                status=status.HTTP_200_OK,
            )

        # ---------- SIGN ----------
        sign_result = upload_file_to_s3(
            data['marketing_partner_sign_s3_key'],
            folder="marketing_partner_agreements/partner_sign",
        )
        if not sign_result:
            return Response(
                {"success": False, "message": "Failed to upload signature."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        agreement.marketing_partner_sign_s3_key = sign_result['key']

        agreement.agreement_stage = "signed_by_partner"
        agreement.partner_signed_at = timezone.now()

        agreement.save(update_fields=[
            "marketing_partner_sign_s3_key",
            "agreement_stage",
            "partner_signed_at",
            "updated_at",
        ])

        return Response(
            {"success": True, "message": "Agreement signed by partner. Awaiting admin.",
             "data": {
                 "agreement_id": agreement.id,
                 "agreement_number": agreement.agreement_number,
                 "status": agreement.status,
                 "agreement_stage": agreement.agreement_stage,
                 "partner_signed_at": agreement.partner_signed_at,
                 "adhar_number": agreement.adhar_number,
                 "pan_number": agreement.pan_number,
                 "marketing_partner_sign_url": (
                     f"https://{settings.AWS_STORAGE_BUCKET_NAME}"
                     f".s3.amazonaws.com/{agreement.marketing_partner_sign_s3_key}"
                 ),
             }},
            status=status.HTTP_200_OK,
        )


# =====================================================================
# ============  MARKETING PARTNER — 4. ADMIN APPROVE / REJECT  ========
# =====================================================================
class MarketingPartnerAgreementStatusAPIView(APIView):
    # Approvals / status changes: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        try:
            agreement_id = request.data.get("agreement_id")
            action = request.data.get("status")
            rejection_reason = request.data.get("rejection_reason")

            if not agreement_id:
                return Response(
                    {"success": False, "message": "agreement_id is required."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if action not in ["approved", "rejected"]:
                return Response(
                    {"success": False,
                     "message": "status must be either 'approved' or 'rejected'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if action == "rejected" and not rejection_reason:
                return Response(
                    {"success": False,
                     "message": "rejection_reason is required when rejecting."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                agreement = MarketingPartnerAgreement.objects.get(id=agreement_id)
            except MarketingPartnerAgreement.DoesNotExist:
                return Response(
                    {"success": False,
                     "message": "Marketing Partner Agreement not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if action == "approved" and agreement.agreement_stage != "signed_by_partner":
                return Response(
                    {"success": False,
                     "message": "Cannot approve: agreement is not yet signed by partner. "
                                f"Current stage: {agreement.agreement_stage}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if action == "approved":
                agreement.status = "approved"
                agreement.agreement_stage = "finalized"
                agreement.approved_by = request.user if request.user.is_authenticated else None
                agreement.approved_at = timezone.now()
                agreement.rejection_reason = None
                agreement.save(update_fields=[
                    "status", "agreement_stage", "approved_by",
                    "approved_at", "rejection_reason", "updated_at",
                ])
                return Response(
                    {"success": True,
                     "message": "Marketing Partner Agreement approved successfully.",
                     "data": {
                         "agreement_id": agreement.id,
                         "agreement_number": agreement.agreement_number,
                         "marketing_partner_id": agreement.marketing_partner_id,
                         "status": agreement.status,
                         "agreement_stage": agreement.agreement_stage,
                         "approved_by": agreement.approved_by_id,
                         "approved_at": agreement.approved_at,
                     }},
                    status=status.HTTP_200_OK,
                )

            agreement.status = "rejected"
            agreement.agreement_stage = "rejected"
            agreement.rejection_reason = rejection_reason
            agreement.approved_by = None
            agreement.approved_at = None
            agreement.save(update_fields=[
                "status", "agreement_stage", "rejection_reason",
                "approved_by", "approved_at", "updated_at",
            ])
            return Response(
                {"success": True,
                 "message": "Marketing Partner Agreement rejected successfully.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "marketing_partner_id": agreement.marketing_partner_id,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "rejection_reason": agreement.rejection_reason,
                 }},
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False,
                 "message": "Failed to update Marketing Partner Agreement status.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  MARKETING PARTNER — 5. MY (approved, existing)  =======
# =====================================================================
class MyMarketingPartnerAgreementListAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            agreements = (
                MarketingPartnerAgreement.objects
                .filter(marketing_partner__user=request.user, status="approved")
                .select_related('marketing_partner', 'created_by', 'approved_by')
                .order_by('-created_at')
            )

            def s3_url(key):
                if not key:
                    return None
                return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"

            data = [{
                "agreement_id": a.id,
                "agreement_number": a.agreement_number,
                "agreement_role": a.agreement_role,
                "agreement_start_date": a.agreement_start_date,
                "agreement_end_date": a.agreement_end_date,
                "marketing_partner_id": a.marketing_partner_id,
                "marketing_partner_name": a.marketing_partner_name,
                "marketing_partner_address": a.marketing_partner_address,
                "adhar_number": a.adhar_number,
                "pan_number": a.pan_number,
                "company_commission_percentage": str(a.company_commission_percentage),
                "profit_share_percentage": str(a.profit_share_percentage),
                "selling_commission_percentage": str(a.selling_commission_percentage),
                "additional_points": a.additional_points,
                "qnx_mart_representative": a.qnx_mart_representative,
                "remarks": a.remarks,
                "qnx_mart_sign_url": s3_url(a.qnx_mart_sign_s3_key),
                "marketing_partner_sign_url": s3_url(a.marketing_partner_sign_s3_key),
                "qnx_mart_picture_url": s3_url(a.qnx_mart_picture_s3_key),
                "marketing_partner_picture_url": s3_url(a.marketing_partner_picture_s3_key),
                "uploaded_agreement_pdf_url": s3_url(a.uploaded_agreement_pdf_s3_key),
                "status": a.status,
                "agreement_stage": a.agreement_stage,
                "approved_by": a.approved_by_id,
                "approved_at": a.approved_at,
                "created_by": a.created_by_id,
                "created_at": a.created_at,
                "updated_at": a.updated_at,
            } for a in agreements]

            return Response(
                {"success": True,
                 "message": "My approved Marketing Partner Agreements fetched successfully.",
                 "count": len(data), "data": data},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False,
                 "message": "Failed to fetch my Marketing Partner Agreements.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  MARKETING PARTNER — 6. MY LIST (any stage)  ===========
# =====================================================================
class MyMarketingPartnerAgreementListAllAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            agreements = (
                MarketingPartnerAgreement.objects
                .filter(marketing_partner__user=request.user)
                .select_related('marketing_partner')
                .order_by('-created_at')
            )

            def s3_url(key):
                if not key:
                    return None
                return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"

            data = []
            for a in agreements:
                data.append({
                    "agreement_id": a.id,
                    "agreement_number": a.agreement_number,
                    "agreement_role": a.agreement_role,
                    "agreement_start_date": a.agreement_start_date,
                    "agreement_end_date": a.agreement_end_date,
                    "marketing_partner_id": a.marketing_partner_id,
                    "marketing_partner_name": a.marketing_partner_name,
                    "marketing_partner_address": a.marketing_partner_address,
                    "adhar_number": a.adhar_number,
                    "pan_number": a.pan_number,
                    "company_commission_percentage": str(a.company_commission_percentage),
                    "profit_share_percentage": str(a.profit_share_percentage),
                    "selling_commission_percentage": str(a.selling_commission_percentage),
                    "additional_points": a.additional_points,
                    "qnx_mart_representative": a.qnx_mart_representative,
                    "remarks": a.remarks,
                    "qnx_mart_sign_url": s3_url(a.qnx_mart_sign_s3_key),
                    "marketing_partner_sign_url": s3_url(a.marketing_partner_sign_s3_key),
                    "qnx_mart_picture_url": s3_url(a.qnx_mart_picture_s3_key),
                    "marketing_partner_picture_url": s3_url(a.marketing_partner_picture_s3_key),
                    "uploaded_agreement_pdf_url": s3_url(a.uploaded_agreement_pdf_s3_key),
                    "status": a.status,
                    "agreement_stage": a.agreement_stage,
                    "partner_signed_at": a.partner_signed_at,
                    "approved_by": a.approved_by_id,
                    "approved_at": a.approved_at,
                    "rejection_reason": a.rejection_reason,
                    "created_by": a.created_by_id,
                    "created_at": a.created_at,
                    "updated_at": a.updated_at,
                })

            return Response(
                {"success": True, "message": "My agreements fetched successfully.",
                 "count": len(data), "data": data},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to fetch agreements.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  MARKETING PARTNER — 7. DOWNLOAD  ======================
# =====================================================================
class MarketingPartnerAgreementDownloadAPIView(APIView):
    # That agreement's company/partner login or an admin (checked in post).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        agreement_id = request.data.get("agreement_id")
        if not agreement_id:
            return Response(
                {"success": False, "message": "Validation failed.",
                 "errors": {"agreement_id": ["This field is required."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            agreement = (
                MarketingPartnerAgreement.objects
                .select_related("marketing_partner")
                .get(id=agreement_id)
            )
        except MarketingPartnerAgreement.DoesNotExist:
            return Response(
                {"success": False, "message": "Agreement not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not can_access_partner(request.user, agreement.marketing_partner):
            return Response(
                {"success": False, "message": "You are not allowed to download this agreement."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            pdf, digest = render_partner_agreement(agreement)
        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False, "message": "Failed to generate PDF.", "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'inline; filename="agreement_{agreement.agreement_number}.pdf"'
        )
        resp["X-Document-Hash"] = digest
        return resp



# =====================================================================
# ============  MARKETING PARTNER AGREEMENT — TERMINATE  ==============
# =====================================================================
class MarketingPartnerAgreementTerminateAPIView(APIView):
    """
    POST /agreement/marketing-partner-agreement/terminate/
    Body: {"agreement_id": 17, "rejection_reason": "..."}
    Admin only (after removing auth — open for now).
    Allowed only when agreement_stage == 'finalized'.
    """

    # Approvals / status changes: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    @transaction.atomic
    def post(self, request):
        try:
            agreement_id = request.data.get("agreement_id")
            reason = (request.data.get("rejection_reason") or "").strip()

            if not agreement_id:
                return Response(
                    {"success": False, "message": "agreement_id is required."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not reason:
                return Response(
                    {"success": False,
                     "message": "rejection_reason is required when terminating."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                agreement = MarketingPartnerAgreement.objects.get(id=agreement_id)
            except MarketingPartnerAgreement.DoesNotExist:
                return Response(
                    {"success": False,
                     "message": "Marketing Partner Agreement not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if agreement.agreement_stage == "terminated":
                return Response(
                    {"success": False,
                     "message": "Marketing Partner Agreement is already terminated.",
                     "data": {
                         "agreement_id": agreement.id,
                         "status": agreement.status,
                         "agreement_stage": agreement.agreement_stage,
                         "rejection_reason": agreement.rejection_reason,
                     }},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if agreement.agreement_stage == "rejected":
                return Response(
                    {"success": False,
                     "message": "Cannot terminate a rejected agreement."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            agreement.agreement_stage = "terminated"
            agreement.status = "rejected"
            agreement.rejection_reason = reason
            agreement.save(update_fields=[
                "agreement_stage", "status", "rejection_reason", "updated_at",
            ])

            return Response(
                {"success": True,
                 "message": "Marketing Partner Agreement terminated successfully.",
                 "data": {
                     "agreement_id": agreement.id,
                     "agreement_number": agreement.agreement_number,
                     "marketing_partner_id": agreement.marketing_partner_id,
                     "status": agreement.status,
                     "agreement_stage": agreement.agreement_stage,
                     "rejection_reason": agreement.rejection_reason,
                     "terminated_at": agreement.updated_at,
                 }},
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            traceback.print_exc()
            return Response(
                {"success": False,
                 "message": "Failed to terminate Marketing Partner Agreement.",
                 "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# =====================================================================
# ============  SHARED — SAMPLE DOWNLOAD  =============================
# =====================================================================
class SampleAgreementDownloadAPIView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        kind = (request.data.get("type") or "").strip().lower()
        if not kind:
            return Response(
                {"success": False, "message": "Validation failed.",
                 "errors": {"type": ["This field is required."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if kind == "company":
            pdf, digest = render_sample_company_agreement()
            filename = "sample_company_agreement.pdf"
        elif kind == "marketing_partner":
            pdf, digest = render_sample_partner_agreement()
            filename = "sample_marketing_partner_agreement.pdf"
        else:
            return Response(
                {"success": False, "message": "Validation failed.",
                 "errors": {"type": ["Must be 'company' or 'marketing_partner'."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{filename}"'
        resp["X-Document-Hash"] = digest
        return resp
