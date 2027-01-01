# CHANGES.md — current iteration only

## Iteration: 30 — Commission reversal when an order is refunded (2027-01-01)

Goal: AUDIT S2/S8 follow-up — wallet commission is credited when an order is DELIVERED; if that order is later returned and refunded, the company, platform and marketing-partner wallets kept the money.

Files changed:
- `commission/services.py` (new) — `reverse_commission_for_order(order, reason)`: for each of the three ledgers (company, platform, marketing partner) that has CREDIT rows for the order, locks the wallet, subtracts exactly what was credited, and writes a DEBIT row (same product/percentages, description "Reversal (refund) ..."). Idempotent: a ledger that already has a DEBIT for the order is skipped. Orders never credited (e.g. cancelled before delivery) change nothing. A balance may go negative if the money was already paid out (a debt to settle).
- `payment/services/refunds.py` — (a) refunds are now allowed for orders in status `CANCELLED` **or `RETURNED`** (goods came back after delivery); (b) when a refund becomes `processed` (immediately, or on the `refund.processed` webhook) the commission is reversed. A refund that is still `pending` keeps the commission. If the reversal crashes on the direct path it is logged and the webhook retries it; on the webhook path an error returns 500 so Razorpay retries.
- `commission/tests.py`, `payment/tests.py` — 5 tests (exact amounts + once only; never-credited order untouched; negative balance allowed; returned-order refund reverses once; pending refund keeps commission until `refund.processed`).
- `payment/views.py` — the admin refund list now also shows RETURNED paid orders awaiting a refund.
- `PROJECT_MAIN.md`, `AUDIT.md`, `FRONTEND_UPDATES.md`.

Behaviour impact: only refunds are affected (feature from iteration 29). Existing commission crediting is unchanged.
Migrations: none. Env vars: none.

Verification: `python manage.py test commission shiprocket payment order state` — 73 tests OK on SQLite; `manage.py check` clean, no migration drift. The marketing-partner ledger uses the same code path but has no dedicated test (needs a full MarketingPartner fixture). Not run against MySQL.

Not done: no reversal for partial refunds (refunds are full-order only); return orders (`ReturnOrder`) still do not trigger a refund or reversal by themselves — the admin refunds the RETURNED order; commission already reversed stays reversed even if the refund record later fails (a processed refund never fails); no admin screen for negative wallet balances.

Remaining: S10 leftovers (return/RTO restock, variants, legacy create-order, CompanyStockAPIView), S7 leftovers, and the original C1-C5 / H items.
