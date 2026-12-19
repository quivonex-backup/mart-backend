import logging
import requests

from django.conf import settings
from django.utils import timezone


logger = logging.getLogger(__name__)



#=======================================================
#-----------PROPERTY VALIDITY SUBSCRIPTION--------------
#=======================================================


PROPERTY_SUBSCRIPTION_TEMPLATE = (
    "qnx_real_estate_property_subscription_success"
)


def normalize_whatsapp_number(phone_number):
    """
    Convert an Indian mobile number into WATI-compatible format.
    Example: 9876543210 -> 919876543210
    """

    if not phone_number:
        return None

    phone = "".join(
        character
        for character in str(phone_number)
        if character.isdigit()
    )

    if phone.startswith("0"):
        phone = phone[1:]

    if len(phone) == 10:
        phone = "91" + phone

    if len(phone) < 10:
        return None

    return phone


def send_wati_template_message(
    phone_number,
    template_name,
    parameters,
    broadcast_name
):
    """
    Generic WATI template sender.

    parameters must be a list of strings in template placeholder order.
    """

    try:
        api_url = getattr(settings, "WATI_API_URL", None)
        access_token = getattr(settings, "WATI_ACCESS_TOKEN", None)

        if not api_url or not access_token:
            logger.error("WATI API configuration is missing.")
            return {
                "success": False,
                "message": "WATI configuration is missing."
            }

        whatsapp_number = normalize_whatsapp_number(phone_number)

        if not whatsapp_number:
            logger.error("Invalid WhatsApp number: %s", phone_number)
            return {
                "success": False,
                "message": "Invalid WhatsApp number."
            }

        url = (
            f"{api_url.rstrip('/')}"
            "/api/v1/sendTemplateMessage"
        )

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }

        payload = {
            "template_name": template_name,
            "broadcast_name": broadcast_name,
            "parameters": [
                {
                    "name": str(index + 1),
                    "value": str(value)
                }
                for index, value in enumerate(parameters)
            ]
        }

        response = requests.post(
            url,
            params={
                "whatsappNumber": whatsapp_number
            },
            headers=headers,
            json=payload,
            timeout=15
        )

        try:
            response_data = response.json()
        except ValueError:
            response_data = {
                "response": response.text
            }

        if response.ok:
            return {
                "success": True,
                "status_code": response.status_code,
                "data": response_data
            }

        logger.error(
            "WATI message failed. Status: %s, Response: %s",
            response.status_code,
            response_data
        )

        return {
            "success": False,
            "status_code": response.status_code,
            "data": response_data
        }

    except requests.RequestException:
        logger.exception("WATI request failed.")

        return {
            "success": False,
            "message": "WATI request failed."
        }

    except Exception:
        logger.exception("Unexpected WATI error.")

        return {
            "success": False,
            "message": "Unexpected WATI error."
        }


def format_whatsapp_datetime(value):
    if not value:
        return "N/A"

    return timezone.localtime(value).strftime("%d %b %Y")



def send_property_subscription_success_message(
    payment,
    previous_expiry,
    new_expiry
):
    """
    Send property subscription confirmation to the seller.
    """

    try:
        user = payment.user
        property_obj = payment.property
        plan = payment.plan

        seller_name = (
            user.name
            or user.get_full_name()
            or user.username
        )

        parameters = [
            seller_name,                                  # {{1}}
            property_obj.title,                           # {{2}}
            plan.name,                                    # {{3}}
            plan.days,                                    # {{4}}
            format_whatsapp_datetime(previous_expiry)
            if previous_expiry else "First-time activation",  # {{5}}
            format_whatsapp_datetime(new_expiry),         # {{6}}
            f"{payment.amount:.2f}",                      # {{7}}
            payment.razorpay_payment_id,                  # {{8}}
            format_whatsapp_datetime(payment.paid_at)     # {{9}}
        ]

        return send_wati_template_message(
            phone_number=user.phone_number,
            template_name=PROPERTY_SUBSCRIPTION_TEMPLATE,
            parameters=parameters,
            broadcast_name="Real Estate Property Subscription"
        )

    except Exception:
        logger.exception(
            "Failed to send property subscription notification. "
            "Payment ID: %s",
            payment.id
        )

        return {
            "success": False,
            "message": "Could not prepare WhatsApp notification."
        }




#=======================================================
#-----------CUSTOMER REAL ESTATE ENQUIRY----------------
#=======================================================


CUSTOMER_SUBSCRIPTION_TEMPLATE = (
    "qnx_real_estate_buyer_enquiry_subscription_success"
)


def send_customer_subscription_success_message(
    payment_record,
    subscription
):
    """
    Send buyer enquiry subscription confirmation
    after successful payment.
    """

    try:
        user = payment_record.user
        plan = subscription.plan

        customer_name = (
            user.name
            or user.get_full_name()
            or user.username
        )

        parameters = [
            customer_name,                              # {{1}}
            plan.name,                                  # {{2}}
            subscription.enquiry_limit,                 # {{3}}
            subscription.remaining_enquiries,           # {{4}}
            plan.duration_days,                         # {{5}}
            format_whatsapp_datetime(subscription.start_date),  # {{6}}
            format_whatsapp_datetime(subscription.end_date),    # {{7}}
            f"{payment_record.amount:.2f}",             # {{8}}
            payment_record.razorpay_payment_id          # {{9}}
        ]

        return send_wati_template_message(
            phone_number=user.phone_number,
            template_name=CUSTOMER_SUBSCRIPTION_TEMPLATE,
            parameters=parameters,
            broadcast_name="Real Estate Buyer Enquiry Subscription"
        )

    except Exception:
        logger.exception(
            "Failed to send customer subscription WhatsApp notification. "
            "Payment record ID: %s",
            payment_record.id
        )

        return {
            "success": False,
            "message": "Could not prepare WhatsApp notification."
        }





#=======================================================
#-----------BAZZAR comunication-------------------------
#=======================================================



BAZAAR_COMMUNICATION_TEMPLATE = (
    "qnx_communication_subscription_success"
)


def format_bazaar_entitlement(
    limit,
    unlimited,
    limit_period,
    feature_name
):
    """
    Format the purchased conversation or enquiry allowance.
    """

    if unlimited:
        return f"Unlimited {feature_name}"

    if not limit:
        return f"{feature_name.capitalize()} not included"

    period_labels = {
        "daily": "per day",
        "weekly": "per week",
        "monthly": "per month",
        "subscription": "for the entire subscription",
    }

    period_text = period_labels.get(
        limit_period,
        "for the entire subscription"
    )

    return f"{limit} {feature_name} {period_text}"


def send_bazaar_communication_subscription_message(
    payment,
    subscription
):
    """
    Send WhatsApp confirmation after successful
    Bazaar communication subscription activation.
    """

    try:
        user = payment.user

        customer_name = (
            user.name
            or user.get_full_name()
            or user.username
        )

        chat_entitlement = format_bazaar_entitlement(
            limit=subscription.chat_limit_snapshot,
            unlimited=subscription.chat_unlimited_snapshot,
            limit_period=subscription.chat_limit_period_snapshot,
            feature_name="conversations"
        )

        enquiry_entitlement = format_bazaar_entitlement(
            limit=subscription.enquiry_limit_snapshot,
            unlimited=subscription.enquiry_unlimited_snapshot,
            limit_period=subscription.enquiry_limit_period_snapshot,
            feature_name="enquiries"
        )

        parameters = [
            customer_name,                                  # {{1}}
            subscription.plan.name,                         # {{2}}
            chat_entitlement,                               # {{3}}
            enquiry_entitlement,                            # {{4}}
            subscription.duration_days_snapshot,            # {{5}}
            format_whatsapp_datetime(subscription.starts_at),  # {{6}}
            format_whatsapp_datetime(subscription.expires_at),  # {{7}}
            (
                f"₹ {payment.amount:.2f}"
                if payment.currency == "INR"
                else f"{payment.currency} {payment.amount:.2f}"
            ),                                               # {{8}}
            payment.razorpay_payment_id                     # {{9}}
        ]

        return send_wati_template_message(
            phone_number=user.phone_number,
            template_name=BAZAAR_COMMUNICATION_TEMPLATE,
            parameters=parameters,
            broadcast_name="QNX Communication Subscription"
        )

    except Exception:
        logger.exception(
            "Failed to send Bazaar communication subscription "
            "WhatsApp notification. Payment ID: %s",
            payment.id
        )

        return {
            "success": False,
            "message": "Could not prepare WhatsApp notification."
        }
