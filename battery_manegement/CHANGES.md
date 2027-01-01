# CHANGES.md — current iteration only

## Iteration: 28 — Optional auto Shiprocket order after PREPAID payment (2027-01-01)

Goal: owner decision "Auto for PREPAID only". Today every order waits for admin confirmation; now a PAID PREPAID order can create its Shiprocket order by itself. COD still needs admin confirmation, and AWB/courier assignment stays an admin step.

Files changed:
- `shiprocket/views.py` — the body of `ShiprocketCreateOrderAPIView._create_locked` (payment check, already-confirmed/shipment-exists guards, payload, Shiprocket call, local save) moved unchanged into module function `create_shiprocket_order_for_order(order, confirmed_by=None)`; the endpoint calls it with the admin. Only change in logic: `admin_confirmed_by` uses `confirmed_by` (None for automatic). Admin endpoint behaviour is identical.
- `shiprocket/auto_create.py` (new) — `auto_create_after_payment(order_ids)`: does nothing unless the setting is on; per order it locks the row and only proceeds for PREPAID + paid + not confirmed + status PENDING (so COD, unpaid, cancelled/expired and repeat calls are skipped); never raises; failures are logged and the order stays for the admin retry.
- `payment/views.py` (`VerifyRazorpayPaymentAPIView`) — after saving the payment, calls the auto step; the per-order `shipping` result shows `stage: SHIPROCKET_ORDER_CREATED` when created, else `AWAITING_ADMIN_CONFIRMATION` as before.
- `payment/services/razorpay_webhook.py` — same auto step after a payment is recorded (covers buyers who closed the tab). Replays act as a harmless retry.
- `battery_manegement/settings.py`, `.env.example` — `SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT` (default False).
- `shiprocket/tests.py`, `payment/tests.py` — 7 tests (off by default; paid PREPAID gets shipment + confirmed with no admin user; COD/unpaid/cancelled/repeat skipped; Shiprocket failure leaves it PENDING; webhook triggers it once).
- `PROJECT_MAIN.md`, `FRONTEND_UPDATES.md`.

Behaviour impact: none while the setting is False (default). When True: a paid PREPAID order gets `admin_confirmed=True` (`admin_confirmed_by` empty), status CONFIRMED and a Shipment with a Shiprocket shipment id, without an admin. No AWB is assigned.
Migrations: none. Env var: `SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True` to enable.

How to use: set it in `.env`, restart. Admin still calls `shipping/assign-awb/` for each shipment. If Shiprocket was down, the order stays unconfirmed — use `shiprocket-create-order` as before.

Verification: `python manage.py test commission shiprocket payment order state` — 60 tests OK on SQLite (Shiprocket mocked); `manage.py check` clean, no migration drift. Not run against the real Shiprocket or MySQL.

Note: the unused older `create_shiprocket_for_paid_order` in `payment/views.py` (creates order + AWB, no GST/HSN) was left untouched and is not used by this flow.

Remaining: S8 refunds/commission reversal, S10 leftovers, S7 leftovers. Idea: a periodic retry for unconfirmed paid PREPAID orders if Shiprocket was down.
