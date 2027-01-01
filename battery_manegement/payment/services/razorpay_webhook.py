"""Razorpay webhook handling for Shiprocket checkout payments.

The buyer's browser normally calls ``razorpay/verify-payment/``. If the tab
is closed after paying, Razorpay still calls the webhook, so the payment is
recorded anyway. Every step is idempotent and verify-payment keeps working.
"""

import hashlib
import hmac
import logging
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from payment.models import RazorpayPayment
from shiprocket.models import ShipCheckout

logger = logging.getLogger(__name__)

HANDLED_EVENTS = (
    "payment.captured", "order.paid", "payment.failed",
    "refund.processed", "refund.failed",
)


def signature_is_valid(raw_body, received_signature, secret):
    """Constant-time check of Razorpay's ``X-Razorpay-Signature`` header."""
    if not (raw_body is not None and received_signature and secret):
        return False
    expected = hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, str(received_signature).strip())


def _expected_paise(amount):
    return int(
        (Decimal(str(amount)) * Decimal("100")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def handle_event(event, payload):
    """Apply one Razorpay event. Returns a short result string for the log."""
    if event in ("refund.processed", "refund.failed"):
        from payment.services.refunds import apply_refund_event
        with transaction.atomic():
            return apply_refund_event(event, ((payload.get("refund") or {}).get("entity")) or {})

    entity = ((payload.get("payment") or {}).get("entity")) or {}
    razorpay_order_id = entity.get("order_id")
    razorpay_payment_id = entity.get("id")

    if not razorpay_order_id or not razorpay_payment_id:
        return "ignored: no payment entity"

    with transaction.atomic():
        payment = (
            RazorpayPayment.objects.select_for_update()
            .filter(razorpay_order_id=razorpay_order_id)
            .first()
        )
        if payment is None:
            # Other Razorpay flows (subscriptions, registration) share the
            # account; they are not handled here.
            return "ignored: not a shipping checkout payment"

        if event == "payment.failed":
            if payment.status in ("success", "refunded"):
                return "ignored: payment already successful"
            payment.status = "failed"
            payment.error_code = (entity.get("error_code") or "")[:100] or None
            payment.error_description = entity.get("error_description")
            payment.save(update_fields=["status", "error_code", "error_description", "updated_at"])
            return "payment marked failed"

        # payment.captured / order.paid
        if entity.get("status") != "captured":
            return "ignored: payment not captured"
        if entity.get("currency") != "INR":
            logger.warning("Razorpay webhook currency mismatch for %s", razorpay_order_id)
            return "rejected: currency mismatch"
        if int(entity.get("amount") or 0) != _expected_paise(payment.amount):
            logger.warning("Razorpay webhook amount mismatch for %s", razorpay_order_id)
            return "rejected: amount mismatch"

        if payment.status == "refunded":
            return "ignored: payment already refunded"

        if payment.status == "success":
            if payment.razorpay_payment_id and payment.razorpay_payment_id != razorpay_payment_id:
                logger.warning(
                    "Razorpay webhook: a different payment %s arrived for already "
                    "paid order %s", razorpay_payment_id, razorpay_order_id,
                )
                return "ignored: different payment already recorded"
            already_marked = True
        else:
            already_marked = False

        if payment.checkout_id and not payment.checkout.orders.exclude(status="CANCELLED").exists():
            # Paid after the checkout was cancelled/expired: money taken, no
            # live order. There is no refund flow yet, so flag it loudly.
            logger.error(
                "Razorpay payment %s captured for CANCELLED checkout %s: refund needed.",
                razorpay_payment_id, payment.checkout.checkout_number,
            )

        payment.razorpay_payment_id = razorpay_payment_id
        payment.status = "success"
        payment.payment_method = entity.get("method") or payment.payment_method or ""
        payment.error_code = None
        payment.error_description = None
        payment.save()

        # Idempotently make sure the checkout and every child order are paid.
        if payment.checkout_id:
            ShipCheckout.objects.filter(pk=payment.checkout_id).update(payment_status=True)
            payment.checkout.orders.update(payment_status=True)
        else:
            type(payment.order).objects.filter(pk=payment.order_id).update(payment_status=True)

        order_ids = (
            list(payment.checkout.orders.values_list("id", flat=True))
            if payment.checkout_id else [payment.order_id]
        )

    # Outside the lock/transaction; never raises, payment is already saved.
    from shiprocket.auto_create import auto_create_after_payment
    auto_create_after_payment(order_ids)

    return "already recorded" if already_marked else "payment recorded"
