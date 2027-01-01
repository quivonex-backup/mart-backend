"""Create the Shiprocket order automatically once a PREPAID order is paid.

Off unless ``SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT`` is True. Only the
Shiprocket *order* is created; the courier / AWB is still assigned by an
admin (``assign-awb``). COD orders always wait for admin confirmation.

Never raises: a failure here must not undo a recorded payment. A failed
order simply stays unconfirmed and the admin endpoint remains the retry path.
"""

import logging

from django.conf import settings
from django.db import transaction

from shiprocket.models import ShipOrder

logger = logging.getLogger(__name__)


def auto_create_after_payment(order_ids):
    """Returns the ids of orders whose Shiprocket order was created now."""
    if not getattr(settings, "SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT", False):
        return []

    from shiprocket.views import create_shiprocket_order_for_order

    created = []
    for order_id in order_ids:
        try:
            with transaction.atomic():
                order = ShipOrder.objects.select_for_update().get(pk=order_id)
                if (
                    order.payment_method != "PREPAID"
                    or not order.payment_status
                    or order.admin_confirmed
                    or order.status != "PENDING"
                ):
                    continue
                response = create_shiprocket_order_for_order(order, None)
            if response.status_code == 201:
                created.append(order_id)
            else:
                logger.warning(
                    "Auto Shiprocket create failed for order %s (HTTP %s): %s",
                    order_id, response.status_code,
                    (response.data or {}).get("message"),
                )
        except Exception:
            logger.exception("Auto Shiprocket create crashed for order %s", order_id)
    return created
