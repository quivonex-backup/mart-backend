# CHANGES.md — current iteration only

## Iteration: 29 — Admin-approved Razorpay refunds (2027-01-01)

Goal: AUDIT S8 (refunds). Owner rule: **an admin approves each refund**; nothing is refunded automatically. Cancelling a paid PREPAID order still only cancels it (stock released as before); the admin then refunds it.

Files changed:
- `payment/models.py` + `payment/migrations/0026_razorpayrefund.py` — new `RazorpayRefund` (payment, order, amount, razorpay_refund_id, status pending/processed/failed, reason, error, requested_by).
- `payment/services/refunds.py` (new) — `refund_order(order_id, admin, reason)`, `mark_payment_refunded_if_complete`, `apply_refund_event`.
- `payment/views.py`, `payment/urls.py` — `POST /payment/razorpay/refund/` (admin: `{order_id, reason?}` → 201 `{refund_id, razorpay_refund_id, order_id, amount, status}`) and `POST /payment/razorpay/refunds/` (admin list: `{status?}` → `refunds` + `awaiting_refund` = cancelled paid PREPAID orders with no refund yet, with the buyer's `upi_id`).
- `payment/services/razorpay_webhook.py` — handles `refund.processed` / `refund.failed`; a replayed `payment.captured` can no longer turn a `refunded` payment back into `success`.
- `payment/tests.py` — 8 tests. `PROJECT_MAIN.md`, `AUDIT.md`, `FRONTEND_UPDATES.md`.

Rules enforced: admin only; order must be PREPAID, paid and CANCELLED; refunds the order's full `total_amount` (its share of a multi-company checkout) to the original payment method; one pending/processed refund per order; total refunds never exceed the amount paid; the payment becomes `refunded` only when all of it is refunded. The refund row is saved BEFORE Razorpay is called, so a double click or retry cannot refund twice. Razorpay rejects it -> row `failed`, retry allowed. Timeout/unknown result -> row stays `pending`, order stays blocked, admin gets "check the Razorpay dashboard" (502).

Behaviour impact: new endpoints only; no existing flow changed.
Migrations: `payment 0026_razorpayrefund` (new table) — run `python manage.py migrate payment`. Env vars: none.
REQUIRED setup: add the events `refund.processed` and `refund.failed` to the existing Razorpay webhook so statuses update on their own.

Verification: `python manage.py test commission shiprocket payment order state` — 68 tests OK on SQLite with Razorpay mocked; `manage.py check` clean; migration matches the model. NOT tested against real Razorpay (test mode) or MySQL: please make one small test-mode refund before going live.

Not done: refunds are full-order only (no partial/custom amount); no refund for COD (nothing paid); the buyer is not notified; `ReturnOrder.refund_status` (returns flow) is not connected; commission/wallet credits are NOT reversed when an order is refunded (next item).

Remaining: commission reversal on refund/return, S10 leftovers, S7 leftovers.
