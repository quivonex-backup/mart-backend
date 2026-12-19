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

NEARBY_SUBSCRIPTION_TEMPLATE = (
    "nearby_subscription_payment_success"
)


# =========================================================
# COMMON HELPERS
# =========================================================

def normalize_whatsapp_number(phone_number):
    """
    Normalize an Indian mobile number for WATI.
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
    if not value:
        return "-"

    if timezone.is_aware(value):
        value = timezone.localtime(value)

    return value.strftime("%d %B %Y")


def format_subscription_amount(amount, currency="INR"):
    """
    CustomerSubscriptionPayment.amount is stored in paise.
    Convert paise to rupees for display.
    """

    amount_in_rupees = Decimal(str(amount or 0)) / Decimal("100")

    if currency == "INR":
        return f"₹ {amount_in_rupees:,.2f}"

    return f"{currency} {amount_in_rupees:,.2f}"


# =========================================================
# COMMON WATI TEMPLATE SENDER
# =========================================================

def send_wati_template_message(
    phone_number,
    template_name,
    parameters,
    broadcast_name,
):
    whatsapp_number = normalize_whatsapp_number(phone_number)

    if not whatsapp_number:
        return {
            "success": False,
            "error": "Invalid WhatsApp phone number.",
        }

    api_url = getattr(settings, "WATI_API_URL", None)
    access_token = getattr(settings, "WATI_ACCESS_TOKEN", None)

    if not api_url or not access_token:
        logger.error("WATI API configuration is missing.")

        return {
            "success": False,
            "error": "WATI API configuration is missing.",
        }

    endpoint = (
        api_url.rstrip("/")
        + WATI_SEND_TEMPLATE_ENDPOINT
    )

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
                "value": str(
                    value if value is not None else "-"
                ),
            }
            for index, value in enumerate(parameters, start=1)
        ],
    }

    try:
        response = requests.post(
            endpoint,
            params={
                "whatsappNumber": whatsapp_number
            },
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
                "WATI notification sent. Template: %s",
                template_name,
            )

            return {
                "success": True,
                "status_code": response.status_code,
                "response": response_data,
            }

        logger.error(
            "WATI notification failed. Template: %s, "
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
            "WATI request failed. Template: %s",
            template_name,
        )

        return {
            "success": False,
            "error": "WATI API request failed.",
        }


# =========================================================
# CUSTOMER SUBSCRIPTION PAYMENT SUCCESS
# =========================================================

def send_customer_subscription_success_message(
    payment,
    subscription,
):
    """
    Send WhatsApp confirmation after a customer subscription
    payment has been successfully verified and activated.

    Template parameters:

        {{1}} Customer name
        {{2}} Plan name
        {{3}} Enquiry limit
        {{4}} Subscription duration
        {{5}} Subscription start date
        {{6}} Subscription end date
        {{7}} Amount paid
        {{8}} Razorpay payment ID
        {{9}} Payment date
    """

    try:
        user = payment.user
        plan = payment.plan

        customer_name = (
            getattr(user, "name", None)
            or (
                user.get_full_name()
                if hasattr(user, "get_full_name")
                else None
            )
            or getattr(user, "username", None)
            or "Customer"
        )

        parameters = [
            customer_name,                                  # {{1}}
            plan.name or "-",                               # {{2}}
            str(subscription.enquiry_limit),                # {{3}}
            str(plan.duration_days),                        # {{4}}
            format_whatsapp_datetime(subscription.start_date),  # {{5}}
            format_whatsapp_datetime(subscription.end_date),    # {{6}}
            format_subscription_amount(
                payment.amount,
                payment.currency,
            ),                                               # {{7}}
            payment.razorpay_payment_id or "-",              # {{8}}
            format_whatsapp_datetime(payment.updated_at),    # {{9}}
        ]

        return send_wati_template_message(
            phone_number=getattr(user, "phone_number", None),
            template_name=NEARBY_SUBSCRIPTION_TEMPLATE,
            parameters=parameters,
            broadcast_name="Customer Subscription Activated",
        )

    except Exception:
        logger.exception(
            "Failed to prepare customer subscription "
            "WhatsApp notification. Payment ID: %s",
            getattr(payment, "id", None),
        )

        return {
            "success": False,
            "error": "Could not prepare WhatsApp notification.",
        }