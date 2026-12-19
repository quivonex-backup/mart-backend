import json
import hashlib
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from weasyprint import HTML

SAMPLE_DIR = Path(__file__).resolve().parent / "sample_data"

QNX_SIGN_KEY = "static/agreement/qnx_sign.png"
QNX_STAMP_KEY = "static/agreement/qnx_stamp.png"


def _s3(key):
    if not key:
        return None
    return f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/{key}"


def _base_ctx():
    return {
        "qnx_sign_url": _s3(QNX_SIGN_KEY),
        "qnx_stamp_url": _s3(QNX_STAMP_KEY),
    }


def _render(template_name, ctx):
    html = render_to_string(template_name, ctx)
    pdf = HTML(string=html).write_pdf()
    digest = hashlib.sha256(pdf).hexdigest()
    return pdf, digest


def _load_sample(filename):
    with open(SAMPLE_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


# =====================================================================
# COMPANY AGREEMENT
# =====================================================================
def _build_company_ctx(agreement):
    ctx = _base_ctx()
    ctx.update({
        "agreement_number": agreement.agreement_number,
        "agreement_start_date": agreement.agreement_start_date,
        "agreement_end_date": agreement.agreement_end_date,
        "execution_date": str(agreement.agreement_start_date),
        "company_name": agreement.company.name,
        "company_owner_name": agreement.company_owner_name,
        "company_address": agreement.company_address,
        "seller_adhar_number": agreement.seller_adhar_number,
        "owner_adhar_number": agreement.owner_adhar_number,
        "seller_pan_number": agreement.seller_pan_number,
        "owner_pan_number": agreement.owner_pan_number,
        "additional_points": agreement.additional_points,
        "qnx_representative": agreement.qnx_mart_representative,
        "remarks": agreement.remarks,

        # Used by rejection banner + stage-guarded QNX sign
        "agreement_stage": agreement.agreement_stage,
        "rejection_reason": agreement.rejection_reason or "",

        "company_sign_url": _s3(agreement.company_sign_s3_key),
        "company_stamp_url": _s3(agreement.company_picture_s3_key),

        # QNX sign only appears after admin finalizes
        "qnx_sign_url": (
            _s3(agreement.qnx_mart_sign_s3_key)
            if agreement.agreement_stage == "finalized"
            else None
        ),

        "products": [
            {
                "sr": i,
                "name": ap.product.name,
                "profit_percentage": str(ap.profit_percentage),
            }
            for i, ap in enumerate(
                agreement.agreement_products.select_related("product"),
                start=1,
            )
        ],
        "product_count": agreement.agreement_products.count(),
    })
    return ctx


def render_company_agreement(agreement):
    return _render("agreement/company_agreement.html", _build_company_ctx(agreement))


def render_sample_company_agreement():
    ctx = _base_ctx()
    ctx.update(_load_sample("company_agreement.json"))
    return _render("agreement/company_agreement.html", ctx)


# =====================================================================
# MARKETING PARTNER AGREEMENT
# =====================================================================
def _build_partner_ctx(agreement):
    ctx = _base_ctx()
    ctx.update({
        "agreement_number": agreement.agreement_number,
        "agreement_start_date": agreement.agreement_start_date,
        "agreement_end_date": agreement.agreement_end_date,
        "execution_date": str(agreement.agreement_start_date),
        "partner_name": agreement.marketing_partner_name,
        "partner_address": agreement.marketing_partner_address,
        "adhar_number": agreement.adhar_number,
        "pan_number": agreement.pan_number,
        "company_commission_percentage": str(agreement.company_commission_percentage),
        "profit_share_percentage": str(agreement.profit_share_percentage),
        "selling_commission_percentage": str(agreement.selling_commission_percentage),
        "additional_points": agreement.additional_points,
        "qnx_representative": agreement.qnx_mart_representative,
        "remarks": agreement.remarks,

        "agreement_stage": agreement.agreement_stage,
        "rejection_reason": agreement.rejection_reason or "",

        "partner_sign_url": _s3(agreement.marketing_partner_sign_s3_key),
        "partner_stamp_url": _s3(agreement.marketing_partner_picture_s3_key),

        "qnx_sign_url": (
            _s3(agreement.qnx_mart_sign_s3_key)
            if agreement.agreement_stage == "finalized"
            else None
        ),

        "products": [],
        "product_count": 0,
    })
    return ctx


def render_partner_agreement(agreement):
    return _render(
        "agreement/marketing_partner_agreement.html",
        _build_partner_ctx(agreement),
    )


def render_sample_partner_agreement():
    ctx = _base_ctx()
    ctx.update(_load_sample("marketing_partner_agreement.json"))
    return _render("agreement/marketing_partner_agreement.html", ctx)