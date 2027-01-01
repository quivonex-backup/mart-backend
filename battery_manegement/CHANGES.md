# CHANGES.md — current iteration only

## Iteration: 25 — Razorpay webhook for shipping checkout payments (2027-01-01)

Goal: AUDIT S8 — if a buyer paid and closed the browser before `razorpay/verify-payment/` ran, the payment was never recorded. Razorpay can now tell the server directly.

Files changed:
- `payment/services/razorpay_webhook.py` (new) — `signature_is_valid()` (HMAC-SHA256 of the raw body, constant-time compare) and `handle_event()`.
- `payment/views.py` — new `RazorpayWebhookAPIView` (public route, authenticated only by the signature). Refuses with 503 while `RAZORPAY_WEBHOOK_SECRET` is empty, 400 on a bad signature or bad JSON, 200 for ignored events, 500 on processing errors so Razorpay retries.
- `payment/urls.py` — `POST /payment/razorpay/webhook/`.
- `battery_manegement/settings.py`, `.env.example` — new `RAZORPAY_WEBHOOK_SECRET`.
- `payment/tests.py` — 10 tests.
- `AUDIT.md`, `PROJECT_MAIN.md` — S8 updated, flow note.

What it does: for `payment.captured` / `order.paid`, finds the `RazorpayPayment` by `razorpay_order_id` (row lock), requires status `captured`, currency INR and amount equal to the stored amount, then sets the payment to `success`, stores payment id and method, and marks the checkout and every child order `payment_status=True` (same end state as verify-payment; orders still wait for admin confirmation, no Shiprocket call). For `payment.failed` it records the failure unless the payment already succeeded. Replays are harmless; a second different payment id never replaces a recorded one. Razorpay orders that are not shipping checkouts (subscriptions, registration, etc.) are acknowledged and ignored. `verify-payment/` is unchanged and still works.

Behaviour impact: none until the webhook is configured. Migrations: none.

REQUIRED setup (owner): in the Razorpay dashboard add a webhook to `https://<your-host>/payment/razorpay/webhook/` with events `payment.captured`, `order.paid`, `payment.failed`, choose a secret, and put the same value in `RAZORPAY_WEBHOOK_SECRET` in `.env`. The host must be reachable from the internet (not localhost). Then send a test event from the dashboard and check the server log line "Razorpay webhook ...".

Verification: `python manage.py test commission shiprocket payment order state` — 48 tests OK on SQLite. Not tested against real Razorpay deliveries or MySQL.

Not done (AUDIT S8): refunds (no refund flow or `refund.*` events) and admin rejection of paid orders; the other Razorpay flows (subscriptions, company registration) still rely on their own verify calls only.

Remaining (AUDIT S7 leftovers, S8 refunds, S10): Shiprocket return-method duplicates/prints, refund flow, stock gaps.
