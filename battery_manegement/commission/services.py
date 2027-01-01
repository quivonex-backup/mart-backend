"""Commission reversal for refunded orders."""

import logging
from collections import defaultdict
from decimal import Decimal

from django.db import transaction

from commission.models import (
    CompanyWallet, MarketingPartnerWallet, MarketingPartnerWalletTransaction,
    PlatformWallet, PlatformWalletTransaction, WalletTransaction,
)

logger = logging.getLogger(__name__)

# (transaction model, wallet model) for the three wallets credited on delivery.
_LEDGERS = (
    ("company", WalletTransaction, CompanyWallet),
    ("platform", PlatformWalletTransaction, PlatformWallet),
    ("partner", MarketingPartnerWalletTransaction, MarketingPartnerWallet),
)


def reverse_commission_for_order(order, reason="refund"):
    """Take back the wallet credits paid for ``order`` (idempotent).

    Only wallets that were credited for this order are debited, each by the
    exact amount credited. A wallet that already has a DEBIT for the order is
    skipped, so calling this twice never reverses twice. A balance may go
    negative if the money was already paid out; that is a debt to settle.
    Returns ``{"company": Decimal, "platform": Decimal, "partner": Decimal}``
    with the amounts reversed by this call.
    """
    reversed_now = {name: Decimal("0.00") for name, _, _ in _LEDGERS}
    with transaction.atomic():
        for name, txn_model, wallet_model in _LEDGERS:
            if txn_model.objects.filter(order=order, transaction_type="DEBIT").exists():
                continue
            credits = list(txn_model.objects.filter(order=order, transaction_type="CREDIT"))
            if not credits:
                continue

            per_wallet = defaultdict(list)
            for credit in credits:
                per_wallet[credit.wallet_id].append(credit)

            for wallet_id, wallet_credits in per_wallet.items():
                wallet = wallet_model.objects.select_for_update().get(pk=wallet_id)
                total = sum((c.amount for c in wallet_credits), Decimal("0.00"))
                wallet.balance = wallet.balance - total
                wallet.save(update_fields=["balance", "updated_at"])

                first = wallet_credits[0]
                fields = {
                    "wallet": wallet,
                    "order": order,
                    "product": first.product,
                    "transaction_type": "DEBIT",
                    "amount": total,
                    "commission_percentage": first.commission_percentage,
                    "description": (
                        f"Reversal ({reason}) of commission credited for order "
                        f"{order.order_number}."
                    ),
                }
                if name == "partner":
                    fields["company"] = first.company
                    fields["base_amount"] = first.base_amount
                    fields["commission_type"] = first.commission_type
                elif name == "platform":
                    fields["sale_amount"] = first.sale_amount
                else:
                    fields["sale_amount"] = first.sale_amount
                    fields["company_percentage"] = first.company_percentage
                    fields["platform_commission"] = first.platform_commission
                txn_model.objects.create(**fields)
                reversed_now[name] += total

    if any(reversed_now.values()):
        logger.info("Commission reversed for order %s: %s", order.order_number, reversed_now)
    return reversed_now
