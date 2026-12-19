import uuid

from rest_framework import serializers

from agreement.models import (
    CompanyAgreement,
    AgreementProduct,
    MarketingPartnerAgreement,
)
from product.models import Product


# =====================================================================
# COMPANY — EXISTING (untouched)
# =====================================================================
class AgreementProductCreateSerializer(serializers.Serializer):
    product = serializers.IntegerField()
    profit_percentage = serializers.DecimalField(max_digits=5, decimal_places=2)

    def validate_profit_percentage(self, value):
        if value < 0:
            raise serializers.ValidationError("Profit percentage cannot be negative.")
        if value > 100:
            raise serializers.ValidationError("Profit percentage cannot exceed 100.")
        return value


class CompanyAgreementCreateSerializer(serializers.ModelSerializer):
    agreement_products = AgreementProductCreateSerializer(many=True, required=True)

    class Meta:
        model = CompanyAgreement
        fields = [
            'agreement_number', 'company', 'agreement_role',
            'agreement_start_date', 'agreement_end_date',
            'company_owner_name', 'company_address',
            'seller_adhar_number', 'owner_adhar_number',
            'seller_pan_number', 'owner_pan_number',
            'additional_points', 'qnx_mart_representative',
            'qnx_mart_sign_s3_key', 'company_sign_s3_key',
            'qnx_mart_picture_s3_key', 'company_picture_s3_key',
            'uploaded_agreement_pdf_s3_key',
            'remarks', 'agreement_products',
        ]
        extra_kwargs = {'agreement_number': {'read_only': True}}

    def validate(self, attrs):
        company = attrs.get('company')
        agreement_products = attrs.get('agreement_products', [])
        if not agreement_products:
            raise serializers.ValidationError(
                {'agreement_products': 'At least one product is required.'}
            )
        product_ids = [item['product'] for item in agreement_products]
        if len(product_ids) != len(set(product_ids)):
            raise serializers.ValidationError(
                {'agreement_products': 'Same product cannot be added multiple times.'}
            )
        company_product_ids = set(
            Product.objects.filter(company=company, id__in=product_ids)
            .values_list('id', flat=True)
        )
        invalid_products = [pid for pid in product_ids if pid not in company_product_ids]
        if invalid_products:
            raise serializers.ValidationError({
                'agreement_products':
                    f'Products {invalid_products} do not belong to the selected company.'
            })
        invalid_status_products = Product.objects.filter(
            id__in=product_ids, company=company
        ).exclude(is_active=True, status='approved')
        if invalid_status_products.exists():
            ids = list(invalid_status_products.values_list('id', flat=True))
            raise serializers.ValidationError(
                {'agreement_products': f'Products {ids} are not active and approved.'}
            )
        
        # ---------- NEW: block products already covered by a running agreement ----------
        from datetime import date
        conflicts = (
            AgreementProduct.objects
            .filter(
                product_id__in=product_ids,
                agreement__company=company,
                agreement__agreement_stage__in=[
                    'draft', 'signed_by_company', 'finalized',
                ],
                agreement__agreement_end_date__gte=date.today(),
            )
            .select_related('agreement', 'product')
        )
        if conflicts.exists():
            messages = [
                (
                    f"Product '{c.product.name}' (id {c.product_id}) is already "
                    f"covered under running agreement {c.agreement.agreement_number} "
                    f"(ends {c.agreement.agreement_end_date}). "
                    f"Close or let it expire before including it in a new agreement."
                )
                for c in conflicts
            ]
            raise serializers.ValidationError({'agreement_products': messages})

        return attrs

    def generate_agreement_number(self):
        while True:
            agreement_number = f"AGR-{uuid.uuid4().hex[:10].upper()}"
            if not CompanyAgreement.objects.filter(
                agreement_number=agreement_number
            ).exists():
                return agreement_number

    def create(self, validated_data):
    
        agreement_products = validated_data.pop(
            'agreement_products', []
        )
    
        # Extra protection against duplicate product IDs
        product_ids = [
            item['product']
            for item in agreement_products
        ]
    
        if len(product_ids) != len(set(product_ids)):
            raise serializers.ValidationError({
                "agreement_products": [
                    "Same product cannot be added multiple times."
                ]
            })
    
        # Generate unique agreement number
        agreement_number = self.generate_agreement_number()
    
        # Create company agreement
        agreement = CompanyAgreement.objects.create(
            agreement_number=agreement_number,
            **validated_data
        )
    
        # Check if any products were inserted by another code path
        existing_product_ids = set(
            AgreementProduct.objects.filter(
                agreement=agreement
            ).values_list("product_id", flat=True)
        )
    
        if existing_product_ids:
            raise serializers.ValidationError({
                "agreement_products": [
                    "Products already exist for this new agreement. "
                    "Check for automatic product creation in signals "
                    "or other application code."
                ]
            })
    
        # Create agreement products
        AgreementProduct.objects.bulk_create([
            AgreementProduct(
                agreement=agreement,
                product_id=item['product'],
                profit_percentage=item.get('profit_percentage'),
            )
            for item in agreement_products
        ])
    
        return agreement


# =====================================================================
# MARKETING PARTNER — EXISTING (untouched)
# =====================================================================
class MarketingPartnerAgreementCreateSerializer(serializers.ModelSerializer):

    class Meta:
        model = MarketingPartnerAgreement
        fields = [
            'agreement_number', 'marketing_partner', 'agreement_role',
            'agreement_start_date', 'agreement_end_date',
            'marketing_partner_name', 'marketing_partner_address',
            'adhar_number', 'pan_number',
            'company_commission_percentage', 'profit_share_percentage',
            'selling_commission_percentage',
            'additional_points', 'qnx_mart_representative',
            'qnx_mart_sign_s3_key', 'marketing_partner_sign_s3_key',
            'qnx_mart_picture_s3_key', 'marketing_partner_picture_s3_key',
            'uploaded_agreement_pdf_s3_key', 'remarks',
        ]
        extra_kwargs = {'agreement_number': {'read_only': True}}

    def validate(self, attrs):
        from datetime import date
        marketing_partner = attrs.get('marketing_partner')
        if not marketing_partner:
            return attrs

        running_exists = MarketingPartnerAgreement.objects.filter(
            marketing_partner=marketing_partner,
            agreement_stage__in=[
                'draft', 'signed_by_partner', 'finalized',
            ],
            agreement_end_date__gte=date.today(),
        ).exists()

        if running_exists:
            raise serializers.ValidationError({
                'marketing_partner': (
                    'A running agreement already exists for this marketing '
                    'partner. Close or let it expire before creating a new one.'
                )
            })
        return attrs

    def validate_company_commission_percentage(self, value):
        if value < 0:
            raise serializers.ValidationError("Company commission percentage cannot be negative.")
        if value > 100:
            raise serializers.ValidationError("Company commission percentage cannot exceed 100.")
        return value

    def validate_profit_share_percentage(self, value):
        if value < 0:
            raise serializers.ValidationError("Profit share percentage cannot be negative.")
        if value > 100:
            raise serializers.ValidationError("Profit share percentage cannot exceed 100.")
        return value

    def validate_selling_commission_percentage(self, value):
        if value < 0:
            raise serializers.ValidationError("Selling commission percentage cannot be negative.")
        if value > 100:
            raise serializers.ValidationError("Selling commission percentage cannot exceed 100.")
        return value

    def generate_agreement_number(self):
        while True:
            agreement_number = f"AGR-{uuid.uuid4().hex[:10].upper()}"
            if not MarketingPartnerAgreement.objects.filter(
                agreement_number=agreement_number
            ).exists():
                return agreement_number

    def create(self, validated_data):
        agreement_number = self.generate_agreement_number()
        agreement = MarketingPartnerAgreement.objects.create(
            agreement_number=agreement_number, **validated_data
        )
        return agreement


# =====================================================================
# NEW — signing serializers (used by company-sign / partner-sign)
# Party supplies signature + identity at sign time.
# Rejection path uses only rejection_reason.
# =====================================================================
class CompanyAgreementSignSerializer(serializers.Serializer):
    """
    Company only SIGNS or REJECTS. All identity fields (seller/owner Aadhaar,
    PAN) and the company representative photo are entered by admin at
    create time. The company does not send any of these here.

    SIGN:   company_sign_s3_key only.
    REJECT: rejection_reason only.
    """
    agreement_id = serializers.IntegerField()
    company_sign_s3_key = serializers.FileField(required=False, allow_null=True)
    rejection_reason = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )

    def validate(self, attrs):
        sign = attrs.get("company_sign_s3_key")
        reason = (attrs.get("rejection_reason") or "").strip()

        if sign and reason:
            raise serializers.ValidationError(
                "Cannot both sign and reject in the same request."
            )
        if not sign and not reason:
            raise serializers.ValidationError(
                "Provide either 'company_sign_s3_key' (to sign) "
                "or 'rejection_reason' (to reject)."
            )
        return attrs


class MarketingPartnerAgreementSignSerializer(serializers.Serializer):
    """
    Partner only SIGNS or REJECTS. All identity fields (Aadhaar, PAN) and
    the partner representative photo are entered by admin at create time.
    The partner does not send any of these here.

    SIGN:   marketing_partner_sign_s3_key only.
    REJECT: rejection_reason only.
    """
    agreement_id = serializers.IntegerField()
    marketing_partner_sign_s3_key = serializers.FileField(
        required=False, allow_null=True
    )
    rejection_reason = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )

    def validate(self, attrs):
        sign = attrs.get("marketing_partner_sign_s3_key")
        reason = (attrs.get("rejection_reason") or "").strip()

        if sign and reason:
            raise serializers.ValidationError(
                "Cannot both sign and reject in the same request."
            )
        if not sign and not reason:
            raise serializers.ValidationError(
                "Provide either 'marketing_partner_sign_s3_key' (to sign) "
                "or 'rejection_reason' (to reject)."
            )
        return attrs
