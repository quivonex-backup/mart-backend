
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from enquiry.access import can_access_partner
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAdminUser
from rest_framework_simplejwt.authentication import JWTAuthentication
from shiprocket.models import ShipOrder

from agreement.models import (
    AgreementProduct,
    MarketingPartnerAgreement,
)

from commission.models import (
    CompanyWallet,
    WalletTransaction,
    MarketingPartnerWallet,
    MarketingPartnerWalletTransaction,
    PlatformWallet,
    PlatformWalletTransaction,
)

from enquiry.models import MarketingPartner


def _delivery_webhook_caller_allowed(request):
    """Shiprocket webhook token (x-api-key) or a logged-in admin.

    Returns None when allowed, otherwise the error Response to send.
    """
    import secrets
    from django.conf import settings

    expected = str(getattr(settings, "SHIPROCKET_WEBHOOK_TOKEN", "")).strip()
    received = str(request.headers.get("x-api-key", "")).strip()
    if expected and received and secrets.compare_digest(received, expected):
        return None

    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        role_name = getattr(getattr(user, "role", None), "role_name", "")
        if user.is_staff or user.is_superuser or str(role_name).lower() == "admin":
            return None
        return Response(
            {"success": False, "message": "Admin access required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    return Response(
        {"success": False, "message": "Authentication required."},
        status=status.HTTP_401_UNAUTHORIZED,
    )


class ShiprocketDeliveryWebhookAPIView(APIView):

    # Callers must send the Shiprocket webhook token in the `x-api-key`
    # header (SHIPROCKET_WEBHOOK_TOKEN) or be a logged-in admin (JWT).
    authentication_classes = [JWTAuthentication]
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        denied = _delivery_webhook_caller_allowed(request)
        if denied is not None:
            return denied

        # ==========================================================
        # 1. GET ORDER NUMBER
        # ==========================================================

        order_number = request.data.get("order_number")

        if not order_number:
            return Response(
                {
                    "success": False,
                    "message": "order_number is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================================
        # 2. GET ORDER WITH DATABASE LOCK
        # ==========================================================

        order = (
            ShipOrder.objects
            .select_for_update()
            .select_related(
                "company",
                "product",
                "user"
            )
            .filter(order_number=order_number)
            .first()
        )

        if not order:
            return Response(
                {
                    "success": False,
                    "message": "Order not found.",
                    "order_number": order_number
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # ==========================================================
        # 3. CHECK ORDER STATUS
        # DO NOT CHANGE ORDER STATUS
        # ==========================================================

        if order.status != "DELIVERED":

            return Response(
                {
                    "success": False,
                    "message": (
                        "Commission cannot be processed because "
                        "the order is not delivered yet."
                    ),
                    "order_number": order.order_number,
                    "order_status": order.status,
                    "commission_processed": False,
                    "commission_already_credited": False
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================================
        # 4. CHECK EXISTING WALLET TRANSACTIONS
        # ==========================================================

        company_already_credited = (
            WalletTransaction.objects
            .filter(
                order=order,
                transaction_type="CREDIT"
            )
            .exists()
        )

        platform_already_credited = (
            PlatformWalletTransaction.objects
            .filter(
                order=order,
                transaction_type="CREDIT"
            )
            .exists()
        )

        partner_already_credited = (
            MarketingPartnerWalletTransaction.objects
            .filter(
                order=order,
                transaction_type="CREDIT"
            )
            .exists()
        )

        # ==========================================================
        # 5. SALE AMOUNT (ALL ITEMS OF THIS COMPANY ORDER)
        # ==========================================================
        # A company child order can hold several products. Use the
        # prices stored at checkout. Legacy orders without item rows
        # fall back to the single product on the order.

        order_items = list(
            order.itemss.select_related("product")
        )

        if order_items:

            sale_lines = [
                (
                    item.product,
                    item.quantity or 1,
                    Decimal(str(item.price or 0))
                )
                for item in order_items
            ]

        else:

            sale_lines = [
                (
                    order.product,
                    order.quantity or 1,
                    order.product.final_price
                    or Decimal("0.00")
                )
            ]

        quantity = sum(line[1] for line in sale_lines)

        sale_amount = sum(
            (unit_price * line_qty
             for _, line_qty, unit_price in sale_lines),
            Decimal("0.00")
        ).quantize(Decimal("0.01"))

        if sale_amount <= 0:

            return Response(
                {
                    "success": False,
                    "message": (
                        "Commission cannot be processed because "
                        "sale amount is zero."
                    ),
                    "order_number": order.order_number,
                    "order_status": order.status,
                    "commission_processed": False,
                    "sale_amount": "0.00"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================================
        # 6. AGREEMENT PRODUCT PER ITEM
        # 7. QNX MART GROSS COMMISSION (SUM OF ITEM COMMISSIONS)
        # ==========================================================

        qnx_mart_gross_commission = Decimal("0.00")
        any_agreement_product = False

        for line_product, line_qty, unit_price in sale_lines:

            line_sale = (
                unit_price * line_qty
            ).quantize(Decimal("0.01"))

            agreement_product = (
                AgreementProduct.objects
                .select_related("agreement")
                .filter(
                    agreement__company=order.company,
                    product=line_product,
                    is_active=True
                )
                .first()
            )

            if not agreement_product:
                continue

            any_agreement_product = True

            qnx_mart_percentage = (
                agreement_product.profit_percentage
                or Decimal("0.00")
            )

            if qnx_mart_percentage < 0:
                qnx_mart_percentage = Decimal("0.00")

            if qnx_mart_percentage > 100:
                qnx_mart_percentage = Decimal("100.00")

            qnx_mart_gross_commission += (
                line_sale
                * qnx_mart_percentage
                / Decimal("100")
            ).quantize(Decimal("0.01"))

        company_amount = (
            sale_amount
            - qnx_mart_gross_commission
        ).quantize(Decimal("0.01"))

        # Effective commission percentage across all items.
        effective_commission_percentage = (
            (
                qnx_mart_gross_commission
                * Decimal("100")
                / sale_amount
            ).quantize(Decimal("0.01"))
            if any_agreement_product
            else Decimal("0.00")
        )

        # ==========================================================
        # 8. FIND MARKETING PARTNER
        # ==========================================================

        marketing_partner = None
        partner_commission = Decimal("0.00")
        partner_percentage = Decimal("0.00")
        partner_commission_type = None

        if (
            order.company
            and order.company.referral_code
        ):

            marketing_partner = (
                MarketingPartner.objects
                .filter(
                    referral_code=order.company.referral_code
                )
                .first()
            )

        # ==========================================================
        # 9. MARKETING PARTNER COMMISSION
        # ==========================================================

        if marketing_partner:

            partner_agreement = (
                MarketingPartnerAgreement.objects
                .filter(
                    marketing_partner=marketing_partner,
                    status="approved"
                )
                .order_by("-created_at")
                .first()
            )

            if partner_agreement:

                # Partner personally purchased product
                if (
                    marketing_partner.user_id
                    and order.user_id == marketing_partner.user_id
                ):

                    partner_percentage = (
                        partner_agreement
                        .selling_commission_percentage
                        or Decimal("0.00")
                    )

                    partner_commission_type = (
                        "SELLING_COMMISSION"
                    )

                else:

                    partner_percentage = (
                        partner_agreement
                        .profit_share_percentage
                        or Decimal("0.00")
                    )

                    partner_commission_type = (
                        "PROFIT_SHARE"
                    )

                if partner_percentage < 0:
                    partner_percentage = Decimal("0.00")

                if partner_percentage > 100:
                    partner_percentage = Decimal("100.00")

                # Partner commission is calculated from
                # QNX Mart gross commission.

                if qnx_mart_gross_commission > 0:

                    partner_commission = (
                        qnx_mart_gross_commission
                        * partner_percentage
                        / Decimal("100")
                    ).quantize(Decimal("0.01"))

        # ==========================================================
        # 10. QNX MART NET COMMISSION
        # ==========================================================

        qnx_mart_net_commission = (
            qnx_mart_gross_commission
            - partner_commission
        ).quantize(Decimal("0.01"))

        if qnx_mart_net_commission < 0:
            qnx_mart_net_commission = Decimal("0.00")

        # ==========================================================
        # 11. PREPARE RESPONSE
        # ==========================================================

        response_data = {
            "success": True,
            "message": "Commission processing completed.",

            "order_number": order.order_number,
            "order_status": order.status,

            "commission_processed": False,
            "commission_already_credited": False,

            "product_id": order.product_id,
            "company_id": order.company_id,

            "quantity": quantity,
            "sale_amount": str(sale_amount),

            "company_amount": str(company_amount),

            "qnx_mart_gross_commission": str(
                qnx_mart_gross_commission
            ),

            "qnx_mart_net_commission": str(
                qnx_mart_net_commission
            ),

            "marketing_partner": (
                {
                    "id": marketing_partner.id,
                    "name": marketing_partner.full_name,
                    "referral_code": marketing_partner.referral_code
                }
                if marketing_partner
                else None
            ),

            "marketing_partner_commission": str(
                partner_commission
            ),

            "marketing_partner_percentage": str(
                partner_percentage
            ),

            "marketing_partner_commission_type": (
                partner_commission_type
            ),

            "company_already_credited": (
                company_already_credited
            ),

            "platform_already_credited": (
                platform_already_credited
            ),

            "partner_already_credited": (
                partner_already_credited
            ),
        }

        # ==========================================================
        # 12. CHECK IF ALL REQUIRED WALLETS ARE ALREADY CREDITED
        # ==========================================================

        company_required = company_amount > 0

        platform_required = qnx_mart_net_commission > 0

        partner_required = (
            marketing_partner is not None
            and partner_commission > 0
        )

        company_complete = (
            not company_required
            or company_already_credited
        )

        platform_complete = (
            not platform_required
            or platform_already_credited
        )

        partner_complete = (
            not partner_required
            or partner_already_credited
        )

        if (
            company_complete
            and platform_complete
            and partner_complete
        ):

            response_data["message"] = (
                "Commission already credited for this order. "
                "No duplicate credit processed."
            )

            response_data["commission_processed"] = False
            response_data["commission_already_credited"] = True

            return Response(
                response_data,
                status=status.HTTP_200_OK
            )

        # ==========================================================
        # 13. TRACK NEW CREDITS
        # ==========================================================

        company_credited_now = False
        platform_credited_now = False
        partner_credited_now = False

        # ==========================================================
        # 14. COMPANY WALLET
        # ==========================================================

        if (
            company_required
            and not company_already_credited
        ):

            company_wallet, created = (
                CompanyWallet.objects
                .get_or_create(
                    company=order.company
                )
            )

            company_wallet = (
                CompanyWallet.objects
                .select_for_update()
                .get(pk=company_wallet.pk)
            )

            company_wallet.balance = (
                company_wallet.balance
                + company_amount
            )

            company_wallet.save(
                update_fields=[
                    "balance",
                    "updated_at"
                ]
            )

            WalletTransaction.objects.create(
                wallet=company_wallet,
                order=order,
                product=order.product,

                transaction_type="CREDIT",

                amount=company_amount,

                commission_percentage=(
                    effective_commission_percentage
                ),

                description=(
                    f"Company payout for delivered order "
                    f"{order.order_number}. "
                    f"Sale ₹{sale_amount} - "
                    f"QNX Mart gross commission "
                    f"₹{qnx_mart_gross_commission}"
                )
            )

            company_credited_now = True

        # ==========================================================
        # 15. MARKETING PARTNER WALLET
        # ==========================================================

        if (
            partner_required
            and not partner_already_credited
        ):

            partner_wallet, created = (
                MarketingPartnerWallet.objects
                .get_or_create(
                    marketing_partner=marketing_partner
                )
            )

            partner_wallet = (
                MarketingPartnerWallet.objects
                .select_for_update()
                .get(pk=partner_wallet.pk)
            )

            partner_wallet.balance = (
                partner_wallet.balance
                + partner_commission
            )

            partner_wallet.save(
                update_fields=[
                    "balance",
                    "updated_at"
                ]
            )

            MarketingPartnerWalletTransaction.objects.create(
                wallet=partner_wallet,

                company=order.company,
                order=order,
                product=order.product,

                transaction_type="CREDIT",

                amount=partner_commission,

                commission_percentage=partner_percentage,

                base_amount=qnx_mart_gross_commission,

                commission_type=partner_commission_type,

                description=(
                    f"{partner_commission_type} for "
                    f"delivered order {order.order_number}. "
                    f"Partner commission ₹{partner_commission} "
                    f"deducted from QNX Mart commission."
                )
            )

            partner_credited_now = True

        # ==========================================================
        # 16. QNX MART PLATFORM WALLET
        # ==========================================================

        if (
            platform_required
            and not platform_already_credited
        ):

            platform_wallet, created = (
                PlatformWallet.objects
                .get_or_create(id=1)
            )

            platform_wallet = (
                PlatformWallet.objects
                .select_for_update()
                .get(pk=platform_wallet.pk)
            )

            platform_wallet.balance = (
                platform_wallet.balance
                + qnx_mart_net_commission
            )

            platform_wallet.save(
                update_fields=[
                    "balance",
                    "updated_at"
                ]
            )

            PlatformWalletTransaction.objects.create(
                wallet=platform_wallet,

                order=order,
                product=order.product,

                transaction_type="CREDIT",

                amount=qnx_mart_net_commission,

                commission_percentage=(
                    effective_commission_percentage
                ),

                sale_amount=sale_amount,

                description=(
                    f"QNX Mart NET commission for "
                    f"delivered order {order.order_number}. "
                    f"Gross commission ₹"
                    f"{qnx_mart_gross_commission} - "
                    f"Marketing Partner commission ₹"
                    f"{partner_commission} = "
                    f"Net ₹{qnx_mart_net_commission}"
                )
            )

            platform_credited_now = True

        # ==========================================================
        # 17. UPDATE CREDIT FLAGS
        # ==========================================================

        response_data["company_credited_now"] = (
            company_credited_now
        )

        response_data["platform_credited_now"] = (
            platform_credited_now
        )

        response_data["partner_credited_now"] = (
            partner_credited_now
        )

        any_new_credit = (
            company_credited_now
            or platform_credited_now
            or partner_credited_now
        )

        response_data["commission_processed"] = any_new_credit

        response_data["commission_already_credited"] = False

        # ==========================================================
        # 18. RESPONSE MESSAGE
        # ==========================================================

        if any_new_credit:

            response_data["message"] = (
                "Commission processed successfully "
                "for delivered order."
            )

        else:

            response_data["message"] = (
                "No new wallet credit was required."
            )

        if not any_agreement_product:

            response_data["message"] += (
                " No active AgreementProduct found. "
                "QNX Mart product commission was zero."
            )

        # ==========================================================
        # 19. FINAL RESPONSE
        # ==========================================================

        return Response(
            response_data,
            status=status.HTTP_200_OK
        )



class MarketingPartnerOrderCommissionAPIView(APIView):

    # Only the partner themselves or an admin (checked in post).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        # ======================================================
        # 1. GET REQUEST PARAMETERS
        # ======================================================

        marketing_partner_id = request.data.get(
            "marketing_partner_id"
        )

        order_number = request.data.get(
            "order_number"
        )

        if not marketing_partner_id:
            return Response(
                {
                    "success": False,
                    "message": "marketing_partner_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            marketing_partner_id = int(marketing_partner_id)

            if marketing_partner_id <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return Response(
                {
                    "success": False,
                    "message": "Valid marketing_partner_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not order_number:
            return Response(
                {
                    "success": False,
                    "message": "order_number is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ======================================================
        # 2. FIND MARKETING PARTNER
        # ======================================================

        marketing_partner = (
            MarketingPartner.objects
            .filter(id=marketing_partner_id)
            .first()
        )

        if not marketing_partner:
            return Response(
                {
                    "success": False,
                    "message": "Marketing Partner not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        if not can_access_partner(request.user, marketing_partner):
            return Response(
                {
                    "success": False,
                    "message": "You are not allowed to access this marketing partner."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # ======================================================
        # 3. FIND ORDER
        # ======================================================

        order = (
            ShipOrder.objects
            .filter(order_number=order_number)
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

        # ======================================================
        # 4. FIND MARKETING PARTNER WALLET
        # ======================================================

        partner_wallet = (
            MarketingPartnerWallet.objects
            .filter(marketing_partner=marketing_partner)
            .first()
        )

        # ======================================================
        # 5. FIND ORDER COMMISSION TRANSACTIONS
        # ======================================================

        transactions = (
            MarketingPartnerWalletTransaction.objects
            .filter(
                wallet__marketing_partner=marketing_partner,
                order=order
            )
            .order_by("-created_at", "-id")
        )

        # ======================================================
        # 6. PREPARE TRANSACTION DETAILS
        # ======================================================

        transaction_data = []

        total_credit = 0
        total_debit = 0

        for txn in transactions:

            if txn.transaction_type == "CREDIT":
                total_credit += txn.amount

            elif txn.transaction_type == "DEBIT":
                total_debit += txn.amount

            transaction_data.append(
                {
                    "transaction_id": txn.id,
                    "transaction_type": txn.transaction_type,
                    "amount": str(txn.amount),

                    "commission_percentage": (
                        str(txn.commission_percentage)
                        if txn.commission_percentage is not None
                        else "0.00"
                    ),

                    "base_amount": (
                        str(txn.base_amount)
                        if txn.base_amount is not None
                        else "0.00"
                    ),

                    "commission_type": txn.commission_type,

                    "description": txn.description,

                    "created_at": txn.created_at
                }
            )

        total_commission = total_credit - total_debit

        # ======================================================
        # 7. FINAL RESPONSE
        # ======================================================

        return Response(
            {
                "success": True,
                "message": (
                    "Marketing Partner order commission "
                    "details fetched successfully."
                ),

                "marketing_partner": {
                    "id": marketing_partner.id,
                    "name": marketing_partner.full_name
                },

                "order": {
                    "id": order.id,
                    "order_number": order.order_number,
                    "order_status": order.status
                },

                "commission_summary": {
                    "total_credit": str(total_credit),
                    "total_debit": str(total_debit),
                    "net_commission": str(total_commission),
                    "commission_received": total_credit > 0
                },

                "wallet_balance": (
                    str(partner_wallet.balance)
                    if partner_wallet
                    else "0.00"
                ),

                "transactions": transaction_data
            },
            status=status.HTTP_200_OK
        )



class MarketingPartnerWalletDetailsAPIView(APIView):

    # Only the partner themselves or an admin (checked in post).
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        # ==============================================
        # 1. GET MARKETING PARTNER ID
        # ==============================================

        marketing_partner_id = request.data.get(
            "marketing_partner_id"
        )

        if not marketing_partner_id:
            return Response(
                {
                    "success": False,
                    "message": "marketing_partner_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            marketing_partner_id = int(marketing_partner_id)

            if marketing_partner_id <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return Response(
                {
                    "success": False,
                    "message": "Valid marketing_partner_id is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==============================================
        # 2. GET MARKETING PARTNER
        # ==============================================

        marketing_partner = (
            MarketingPartner.objects
            .filter(id=marketing_partner_id)
            .first()
        )

        if not marketing_partner:
            return Response(
                {
                    "success": False,
                    "message": "Marketing Partner not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        if not can_access_partner(request.user, marketing_partner):
            return Response(
                {
                    "success": False,
                    "message": "You are not allowed to access this marketing partner."
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # ==============================================
        # 3. GET MARKETING PARTNER WALLET
        # ==============================================

        wallet = (
            MarketingPartnerWallet.objects
            .filter(marketing_partner=marketing_partner)
            .first()
        )

        if not wallet:
            return Response(
                {
                    "success": True,
                    "message": "Marketing Partner wallet not created yet.",
                    "marketing_partner": {
                        "id": marketing_partner.id,
                        "name": marketing_partner.full_name
                    },
                    "wallet": {
                        "wallet_id": None,
                        "balance": "0.00",
                        "total_credit": "0.00",
                        "total_debit": "0.00",
                        "total_transactions": 0
                    },
                    "transactions": []
                },
                status=status.HTTP_200_OK
            )

        # ==============================================
        # 4. GET ALL WALLET TRANSACTIONS
        # ==============================================

        transactions = (
            MarketingPartnerWalletTransaction.objects
            .filter(wallet=wallet)
            .select_related("order", "company", "product")
            .order_by("-created_at", "-id")
        )

        # ==============================================
        # 5. CALCULATE TOTAL CREDIT AND DEBIT
        # ==============================================

        totals = transactions.aggregate(
            total_credit=Sum(
                "amount",
                filter=Q(transaction_type="CREDIT")
            ),
            total_debit=Sum(
                "amount",
                filter=Q(transaction_type="DEBIT")
            )
        )

        total_credit = totals["total_credit"] or Decimal("0.00")
        total_debit = totals["total_debit"] or Decimal("0.00")

        # ==============================================
        # 6. PREPARE TRANSACTION HISTORY
        # ==============================================

        transaction_list = []

        for txn in transactions:

            transaction_list.append(
                {
                    "transaction_id": txn.id,

                    "order_id": (
                        txn.order_id if txn.order else None
                    ),

                    "order_number": (
                        txn.order.order_number
                        if txn.order else None
                    ),

                    "order_status": (
                        txn.order.status
                        if txn.order else None
                    ),

                    "company_id": txn.company_id,

                    "company_name": (
                        txn.company.name
                        if txn.company else None
                    ),

                    "product_id": txn.product_id,

                    "transaction_type": txn.transaction_type,

                    "amount": str(txn.amount),

                    "commission_percentage": (
                        str(txn.commission_percentage)
                        if txn.commission_percentage is not None
                        else "0.00"
                    ),

                    "base_amount": (
                        str(txn.base_amount)
                        if txn.base_amount is not None
                        else "0.00"
                    ),

                    "commission_type": txn.commission_type,

                    "description": txn.description,

                    "created_at": txn.created_at
                }
            )

        # ==============================================
        # 7. FINAL RESPONSE
        # ==============================================

        return Response(
            {
                "success": True,
                "message": (
                    "Marketing Partner wallet details "
                    "fetched successfully."
                ),

                "marketing_partner": {
                    "id": marketing_partner.id,
                    "name": marketing_partner.full_name
                },

                "wallet": {
                    "wallet_id": wallet.id,
                    "balance": str(wallet.balance),
                    "total_credit": str(total_credit),
                    "total_debit": str(total_debit),
                    "net_transactions": str(
                        total_credit - total_debit
                    ),
                    "total_transactions": len(transaction_list),
                    "created_at": wallet.created_at,
                    "updated_at": wallet.updated_at
                },

                "transactions": transaction_list
            },
            status=status.HTTP_200_OK
        )
