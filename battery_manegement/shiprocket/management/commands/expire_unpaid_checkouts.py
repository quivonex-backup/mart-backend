"""Cancel PREPAID checkouts that were never paid and give their stock back.

Stock is reserved when a checkout is created, so abandoned PREPAID checkouts
would otherwise hold it forever. Run this on a schedule, e.g. every 10 minutes:

    python manage.py expire_unpaid_checkouts
    python manage.py expire_unpaid_checkouts --minutes 30 --dry-run

Default age: ``SHIPROCKET_UNPAID_CHECKOUT_EXPIRY_MINUTES`` (60).
COD checkouts, paid checkouts and anything the admin already touched are never expired.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from payment.models import RazorpayPayment
from shiprocket.models import ShipCheckout
from shiprocket.stock import release_reserved_stock


def _expirable(checkout, orders):
    """True if nothing shows this checkout was paid or progressed."""
    if checkout.payment_status or not orders:
        return False
    for order in orders:
        if order.payment_status or order.admin_confirmed or order.status != "PENDING":
            return False
    payment = RazorpayPayment.objects.filter(checkout=checkout).first()
    if payment and (payment.status == "success" or payment.razorpay_payment_id):
        return False
    return True


def expire_unpaid_checkouts(minutes, dry_run=False):
    """Returns ``(expired_checkout_numbers, skipped_count)``."""
    cutoff = timezone.now() - timedelta(minutes=minutes)
    candidate_ids = list(
        ShipCheckout.objects.filter(
            payment_method="PREPAID", payment_status=False, created_at__lt=cutoff
        ).values_list("id", flat=True)
    )
    expired, skipped = [], 0
    for checkout_id in candidate_ids:
        with transaction.atomic():
            checkout = ShipCheckout.objects.select_for_update().get(pk=checkout_id)
            orders = list(checkout.orders.select_for_update())
            if not _expirable(checkout, orders):
                skipped += 1
                continue
            if not dry_run:
                for order in orders:
                    order.status = "CANCELLED"
                    order.save(update_fields=["status", "updated_at"])
                    release_reserved_stock(order)
            expired.append(checkout.checkout_number)
    return expired, skipped


class Command(BaseCommand):
    help = "Cancel unpaid PREPAID checkouts older than N minutes and release their stock."

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=None,
                            help="Age in minutes (default: SHIPROCKET_UNPAID_CHECKOUT_EXPIRY_MINUTES).")
        parser.add_argument("--dry-run", action="store_true",
                            help="Only list what would be cancelled.")

    def handle(self, *args, **options):
        minutes = options["minutes"] or getattr(
            settings, "SHIPROCKET_UNPAID_CHECKOUT_EXPIRY_MINUTES", 60
        )
        expired, skipped = expire_unpaid_checkouts(minutes, options["dry_run"])
        verb = "Would cancel" if options["dry_run"] else "Cancelled"
        for number in expired:
            self.stdout.write(f"{verb} {number}")
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {len(expired)} unpaid checkout(s) older than {minutes} min; skipped {skipped}."
        ))
