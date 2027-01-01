"""Razorpay refunds for cancelled, paid shipping orders (admin approved)."""

import logging
from decimal import ROUND_HALF_UP, Decimal

import razorpay
from django.conf import settings
from django.db import transaction
from django.db.models import Sum

from payment.models import RazorpayPayment, RazorpayRefund
from shiprocket.models import ShipOrder

logger = logging.getLogger(__name__)


# CANCELLED: cancelled before delivery. RETURNED: goods came back after delivery.
REFUNDABLE_STATUSES = ("CANCELLED", "RETURNED")


def reverse_commission(order):
    """Take back wallet commission once money has really gone back.

    Nothing to reverse for orders that were never delivered (never credited).
    """
    from commission.services import reverse_commission_for_order
    return reverse_commission_for_order(order, reason="refund")


class RefundError(Exception):
    """A refund cannot be made; ``status_code`` is the HTTP code to return."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def _paise(amount):
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _razorpay_client():
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def refund_order(order_id, requested_by, reason=""):
    """Refund the full amount of one CANCELLED, paid PREPAID order.

    Returns the ``RazorpayRefund``. Raises ``RefundError`` with a message that
    is safe to show to the admin.
    """
    with transaction.atomic():
        order = ShipOrder.objects.select_for_update().filter(pk=order_id).first()
        if order is None:
            raise RefundError("Order not found.", 404)
        if order.payment_method != "PREPAID" or not order.payment_status:
            raise RefundError("Only paid PREPAID orders can be refunded.")
        if order.status not in REFUNDABLE_STATUSES:
            raise RefundError(
                "Only a cancelled or returned order can be refunded. "
                "Cancel the order first.", 409,
            )

        payment = (
            RazorpayPayment.objects.select_for_update()
            .filter(checkout_id=order.checkout_id).first()
            if order.checkout_id
            else RazorpayPayment.objects.select_for_update().filter(order=order).first()
        )
        if payment is None or payment.status not in ("success", "refunded") or not payment.razorpay_payment_id:
            raise RefundError("No successful Razorpay payment found for this order.", 409)

        if order.razorpay_refunds.filter(status__in=("pending", "processed")).exists():
            raise RefundError("A refund for this order is already pending or done.", 409)

        amount = Decimal(str(order.total_amount))
        if amount <= 0:
            raise RefundError("Order amount is zero; nothing to refund.")
        already = (
            payment.refunds.filter(status__in=("pending", "processed"))
            .aggregate(total=Sum("amount"))["total"] or Decimal("0")
        )
        if already + amount > Decimal(str(payment.amount)):
            raise RefundError("Refund would exceed the amount paid.", 409)

        refund = RazorpayRefund.objects.create(
            payment=payment, order=order, amount=amount,
            reason=(reason or "")[:255], requested_by=requested_by,
        )
        payment_id = payment.razorpay_payment_id

    # Razorpay is called outside the lock. The pending row already blocks a
    # second refund for this order.
    try:
        result = _razorpay_client().payment.refund(payment_id, {
            "amount": _paise(amount),
            "speed": "normal",
            "receipt": f"refund-{order.order_number}"[:40],
            "notes": {"order_number": order.order_number, "refund_id": str(refund.pk)},
        })
    except razorpay.errors.BadRequestError as exc:
        refund.status = "failed"
        refund.error_description = str(exc)[:1000]
        refund.save(update_fields=["status", "error_description", "updated_at"])
        raise RefundError(f"Razorpay rejected the refund: {exc}", 400)
    except Exception as exc:
        # Unknown outcome (timeout, network). Keep the row pending so the
        # order is not refunded twice; the admin must check the Razorpay
        # dashboard before deciding.
        logger.exception("Razorpay refund outcome unknown for order %s", order.order_number)
        refund.error_description = f"Outcome unknown: {exc}"[:1000]
        refund.save(update_fields=["error_description", "updated_at"])
        raise RefundError(
            "Razorpay did not confirm the refund. Check the Razorpay dashboard "
            "for this payment before trying again.", 502,
        )

    refund.razorpay_refund_id = result.get("id")
    refund.status = "processed" if result.get("status") == "processed" else "pending"
    refund.error_description = None
    refund.save(update_fields=["razorpay_refund_id", "status", "error_description", "updated_at"])
    mark_payment_refunded_if_complete(refund.payment_id)
    if refund.status == "processed":
        try:
            reverse_commission(order)
        except Exception:
            # The refund is done; the refund.processed webhook retries this.
            logger.exception("Commission reversal failed for order %s", order.order_number)
    return refund


def mark_payment_refunded_if_complete(payment_id):
    """Set the payment to ``refunded`` once processed refunds cover all of it."""
    with transaction.atomic():
        payment = RazorpayPayment.objects.select_for_update().get(pk=payment_id)
        done = (
            payment.refunds.filter(status="processed").aggregate(t=Sum("amount"))["t"]
            or Decimal("0")
        )
        if payment.status == "success" and done >= Decimal(str(payment.amount)):
            payment.status = "refunded"
            payment.save(update_fields=["status", "updated_at"])


def apply_refund_event(event, entity):
    """Handle ``refund.processed`` / ``refund.failed`` from the webhook."""
    refund_id = entity.get("id")
    refund = RazorpayRefund.objects.select_for_update().filter(razorpay_refund_id=refund_id).first()
    if refund is None:
        return "ignored: unknown refund"
    if event == "refund.processed":
        refund.status = "processed"
        refund.error_description = None
    else:
        refund.status = "failed"
        refund.error_description = "Razorpay reported the refund as failed."
    refund.save(update_fields=["status", "error_description", "updated_at"])
    if event == "refund.processed":
        mark_payment_refunded_if_complete(refund.payment_id)
        # Raises on failure so the webhook answers 500 and Razorpay retries.
        reverse_commission(refund.order)
    return f"refund {refund.status}"
