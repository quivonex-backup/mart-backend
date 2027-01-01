# CHANGES.md — current iteration only

## Iteration: 31 — Secure the commission delivery webhook (2027-01-01)

Goal: AUDIT C2 (part) — `POST /commission/shiprocket/delivery-webhook/` was public. It credits the company, platform and partner wallets for a DELIVERED order, so anyone who knew an `order_number` could trigger it (idempotent, so no double credit, but timing was uncontrolled).

Files changed:
- `commission/views.py` — `ShiprocketDeliveryWebhookAPIView` now allows only: (a) the header `x-api-key` equal to `SHIPROCKET_WEBHOOK_TOKEN` (constant-time compare; an empty configured token never matches), or (b) a logged-in admin (JWT: staff, superuser or role `Admin`). Otherwise 401 `Authentication required.`; a logged-in non-admin gets 403 `Admin access required.` The commission calculation is unchanged.
- `commission/tests.py` — existing tests now send the token; 4 new access tests.
- `AUDIT.md`, this file.

Why both credentials: nothing in this repo calls the endpoint and its payload (`order_number`) is not Shiprocket's own format, so the real caller is unknown (an admin screen, or a custom Shiprocket/middleware call). Token OR admin JWT covers either without breaking it.

Behaviour impact: anonymous callers now get 401. **Anything that calls this URL must now send `x-api-key: <SHIPROCKET_WEBHOOK_TOKEN>` or an admin `Authorization: Bearer` token** — check whatever calls it before deploying. Uses the same `SHIPROCKET_WEBHOOK_TOKEN` as the Shiprocket status webhook (already required for that one).
Migrations: none. Env vars: none new.

Verification: `python manage.py test commission shiprocket payment order state` — 77 tests OK on SQLite; `manage.py check` clean.

Remaining in C2 (each changes who may call it; need owner OK): AI image-cleanup execute/preview, FCM test notification, PropertyUpdate. Then the wider C1 public-endpoint list.
