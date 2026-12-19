
import requests
from django.conf import settings


def send_bazaar_enquiry_message(
    owner_phone,
    owner_name,
    listing_title,
    listing_price,
    enquiry_user_name,
    enquiry_user_phone,
    enquiry_message
):
    """
    Send Bazaar enquiry WhatsApp message to listing owner using WATI.
    """

    # ==================================================
    # 1. Owner Mobile Number
    # ==================================================

    owner_phone = (
        str(owner_phone)
        .replace("+", "")
        .replace(" ", "")
        .replace("-", "")
    )

    # India number
    if owner_phone.startswith("0"):
        owner_phone = "91" + owner_phone[1:]

    elif len(owner_phone) == 10:
        owner_phone = "91" + owner_phone

    # ==================================================
    # 2. WATI API URL
    # ==================================================

    url = (
        f"{settings.WATI_API_URL}"
        f"/api/v1/sendTemplateMessage"
    )

    # ==================================================
    # 3. Headers
    # ==================================================

    headers = {
        "Authorization": f"Bearer {settings.WATI_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    # ==================================================
    # 4. Template Parameters
    # ==================================================

    payload = {
        "template_name": "bazaar_enquiry",
        "broadcast_name": "bazaar_enquiry",

        "parameters": [
            {
                "name": "1",
                "value": str(owner_name or "")
            },
            {
                "name": "2",
                "value": str(listing_title or "")
            },
            {
                "name": "3",
                "value": f"₹{listing_price}"
            },
            {
                "name": "4",
                "value": str(enquiry_user_name or "")
            },
            {
                "name": "5",
                "value": str(enquiry_user_phone or "")
            },
            {
                "name": "6",
                "value": str(enquiry_message or "")
            }
        ]
    }

    # ==================================================
    # 5. Send WATI Message
    # ==================================================

    try:

        response = requests.post(
            f"{url}?whatsappNumber={owner_phone}",
            headers=headers,
            json=payload,
            timeout=20
        )

        try:
            response_data = response.json()

        except ValueError:
            response_data = {
                "raw_response": response.text
            }

        return {
            "success": response.ok,
            "status_code": response.status_code,
            "response": response_data
        }

    except requests.RequestException as e:

        return {
            "success": False,
            "status_code": None,
            "response": None,
            "error": str(e)
        }


def send_qnx_chat_product_offer_message(
    seller_phone,
    seller_name,
    service_name,
    item_title,
    accepted_amount,
    buyer_name,
    buyer_phone,
):
    """
    Send an accepted-offer WhatsApp notification to the seller.

    WATI template: qnx_chat_product_offer

    Template parameters:
        {{1}} = Seller name
        {{2}} = Service name
        {{3}} = Product/property/listing title
        {{4}} = Accepted amount
        {{5}} = Buyer name
        {{6}} = Buyer phone number
    """

    # Normalize seller's registered phone number.
    seller_phone = (
        str(seller_phone or "")
        .replace("+", "")
        .replace(" ", "")
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
    )

    if seller_phone.startswith("0") and len(seller_phone) == 11:
        seller_phone = "91" + seller_phone[1:]
    elif len(seller_phone) == 10:
        seller_phone = "91" + seller_phone

    if (
        not seller_phone.isdigit()
        or len(seller_phone) != 12
        or not seller_phone.startswith("91")
    ):
        return {
            "success": False,
            "status_code": None,
            "response": None,
            "error": "Invalid seller phone number.",
        }

    url = (
        f"{settings.WATI_API_URL.rstrip('/')}"
        "/api/v1/sendTemplateMessage"
    )

    headers = {
        "Authorization": f"Bearer {settings.WATI_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    formatted_amount = (
        f"{accepted_amount:,.2f}".rstrip("0").rstrip(".")
    )

    payload = {
        "template_name": "qnx_chat_product_offer",
        "broadcast_name": "qnx_chat_product_offer",
        "parameters": [
            {"name": "1", "value": str(seller_name or "")},
            {"name": "2", "value": str(service_name or "")},
            {"name": "3", "value": str(item_title or "")},
            {"name": "4", "value": formatted_amount},
            {"name": "5", "value": str(buyer_name or "")},
            {"name": "6", "value": str(buyer_phone or "")},
        ],
    }

    try:
        response = requests.post(
            f"{url}?whatsappNumber={seller_phone}",
            headers=headers,
            json=payload,
            timeout=20,
        )

        try:
            response_data = response.json()
        except ValueError:
            response_data = {"raw_response": response.text}

        return {
            "success": response.ok,
            "status_code": response.status_code,
            "response": response_data,
        }

    except requests.RequestException as exc:
        return {
            "success": False,
            "status_code": None,
            "response": None,
            "error": str(exc),
        }
        
        
        
import logging
import re
from decimal import Decimal

import requests

from django.conf import settings
from django.utils import timezone


logger = logging.getLogger(__name__)


# =========================================================
# WATI CONFIGURATION
# =========================================================

WATI_SEND_TEMPLATE_ENDPOINT = "/api/v1/sendTemplateMessage"

BAZAAR_LISTING_PAYMENT_TEMPLATE = "qnx_remart_listing_payment_success"


# =========================================================
# COMMON HELPERS
# =========================================================

def normalize_whatsapp_number(phone_number):
    """
    Normalize Indian phone numbers for WATI.

    Examples:
        9876543210       -> 919876543210
        09876543210      -> 919876543210
        +91 9876543210   -> 919876543210
    """

    if not phone_number:
        return None

    phone = re.sub(r"\D", "", str(phone_number))

    if phone.startswith("0"):
        phone = phone.lstrip("0")

    if len(phone) == 10:
        phone = "91" + phone

    elif len(phone) == 12 and phone.startswith("91"):
        pass

    else:
        return None

    return phone


def format_whatsapp_datetime(value):
    """
    Format a Django datetime for WhatsApp template parameters.
    """

    if not value:
        return "-"

    if timezone.is_aware(value):
        value = timezone.localtime(value)

    return value.strftime("%d %B %Y")


def format_whatsapp_amount(amount):
    """
    Format payment amount in INR.
    """

    if amount is None:
        return "₹ 0.00"

    return f"₹ {Decimal(str(amount)):,.2f}"


# =========================================================
# COMMON WATI TEMPLATE SENDER
# =========================================================

def send_wati_template_message(
    phone_number,
    template_name,
    parameters,
    broadcast_name,
):
    """
    Send a WhatsApp template message using WATI.

    Returns:
        {
            "success": True/False,
            "status_code": int or None,
            "response": dict or str
        }
    """

    whatsapp_number = normalize_whatsapp_number(phone_number)

    if not whatsapp_number:
        return {
            "success": False,
            "status_code": None,
            "error": "Invalid WhatsApp phone number.",
        }

    api_url = getattr(settings, "WATI_API_URL", None)
    access_token = getattr(settings, "WATI_ACCESS_TOKEN", None)

    if not api_url or not access_token:
        logger.error("WATI API configuration is missing.")

        return {
            "success": False,
            "status_code": None,
            "error": "WATI API configuration is missing.",
        }

    endpoint = api_url.rstrip("/") + WATI_SEND_TEMPLATE_ENDPOINT

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    payload = {
        "template_name": template_name,
        "broadcast_name": broadcast_name,
        "parameters": [
            {
                "name": str(index),
                "value": str(value if value is not None else "-"),
            }
            for index, value in enumerate(parameters, start=1)
        ],
    }

    try:
        response = requests.post(
            endpoint,
            params={"whatsappNumber": whatsapp_number},
            json=payload,
            headers=headers,
            timeout=20,
        )

        try:
            response_data = response.json()
        except ValueError:
            response_data = response.text

        if response.ok:
            logger.info(
                "WATI template message sent successfully. "
                "Template: %s, Phone: %s",
                template_name,
                whatsapp_number,
            )

            return {
                "success": True,
                "status_code": response.status_code,
                "response": response_data,
            }

        logger.error(
            "WATI message failed. Template: %s, "
            "Status: %s, Response: %s",
            template_name,
            response.status_code,
            response_data,
        )

        return {
            "success": False,
            "status_code": response.status_code,
            "response": response_data,
        }

    except requests.RequestException:
        logger.exception(
            "WATI API request failed. Template: %s",
            template_name,
        )

        return {
            "success": False,
            "status_code": None,
            "error": "WATI API request failed.",
        }


# =========================================================
# QNX REMART - LISTING PAYMENT SUCCESS
# =========================================================

def send_bazaar_listing_payment_success_message(payment, listing):
    """
    Send WhatsApp notification after successful listing payment.

    Template:
        qnx_remart_listing_payment_success

    Parameters:
        {{1}} Seller name
        {{2}} Listing name
        {{3}} Category
        {{4}} Plan name
        {{5}} Plan duration
        {{6}} Active from
        {{7}} Valid until
        {{8}} Amount paid
        {{9}} Razorpay payment ID
        {{10}} Payment date
    """

    try:
        user = payment.user
        plan = payment.plan

        seller_name = (
            getattr(user, "name", None)
            or user.get_full_name()
            or user.username
            or "Customer"
        )

        category_name = (
            getattr(listing.category, "name", None)
            or "-"
        )

        parameters = [
            seller_name,                                    # {{1}}
            listing.title or "-",                           # {{2}}
            category_name,                                  # {{3}}
            plan.name or "-",                               # {{4}}
            str(plan.duration_days),                        # {{5}}
            format_whatsapp_datetime(listing.active_from),  # {{6}}
            format_whatsapp_datetime(listing.expires_at),   # {{7}}
            format_whatsapp_amount(payment.amount),         # {{8}}
            payment.razorpay_payment_id or "-",             # {{9}}
            format_whatsapp_datetime(payment.paid_at),      # {{10}}
        ]

        return send_wati_template_message(
            phone_number=user.phone_number,
            template_name=BAZAAR_LISTING_PAYMENT_TEMPLATE,
            parameters=parameters,
            broadcast_name="QNX Remart Listing Payment Success",
        )

    except Exception:
        logger.exception(
            "Failed to prepare QNX Remart listing payment notification. "
            "Payment ID: %s",
            getattr(payment, "id", None),
        )

        return {
            "success": False,
            "status_code": None,
            "error": "Could not prepare WhatsApp notification.",
        }       
