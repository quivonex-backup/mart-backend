# CHANGES.md — current iteration only

## Iteration: 10 — Shiprocket pickup registration fix (2026-12-23)

Goal: register pickup during company creation and let company owners change pickup details from QNX.

Files changed:
- `company/shiprocket.py` — validates pickup coordinates, splits addresses longer than 80 characters across `address` and `address_2`, includes `lat`/`long`, checks the Shiprocket response, and creates/reuses a deterministic nickname for each distinct set of pickup details.
- `company/views.py` — registers pickup during company creation and creates/saves a replacement nickname when an owner updates pickup details. Repeating the same request reuses the same nickname. Company update accepts JSON or form data and either `company_id` or `id`. Payment verification avoids rechecking an already saved pickup.
- `PROJECT_MAIN.md` — updates the company onboarding flow.
- `CHANGES.md` — tracks this iteration.

Behaviour impact: company creation registers the pickup immediately. For later edits, QNX registers a new Shiprocket pickup nickname for changed details and updates the company's active nickname only after Shiprocket accepts the new record. Repeating the same request reuses the deterministic nickname instead of creating another duplicate. Older Shiprocket records remain in the account because the public API doesn't document editing or deleting a pickup record. Addresses over Shiprocket's 80-character primary field limit are split at a word boundary with overflow preserved in `address_2`. Verification state is exposed when Shiprocket returns it; QNX does not require OTP verification.

Verification: source reviewed; syntax compilation and `git diff --check` passed before this update; automated tests have not been run for the address-update behavior. No deployment.

Remaining: frontend must include the selected pickup map coordinates as `latitude` and `longitude` during company create and every pickup-address edit. Show the returned active pickup nickname and verification state accurately.

## Iteration: 11 — Shiprocket authentication log redaction (2026-12-26)

- `state/services/shiprocket.py` — removed full Shiprocket authentication response output because it contains a reusable bearer token. Login failures now report only the HTTP status code.
- `shiprocket/views.py` — multi-company checkout persistence failures are now logged with a traceback and return a safe JSON 500 response. Database writes remain inside one transaction, so a failed checkout is rolled back.

Deployment note: this change prevents future token disclosure in service logs. Tokens already written to logs should be treated as exposed and invalidated by rotating the Shiprocket account credentials. This does not yet explain the multi-company checkout 500; the shared log excerpt did not include a Django traceback.

## Iteration: 12 — Align shipping preview and checkout quotes (2026-12-26)

- `state/services/shipping_package.py` — adds one shared package estimator: weight sums across units, length/width use the largest footprint, and height stacks each unit.
- `shiprocket/views.py` and `payment/views.py` — shipping preview, checkout, Shiprocket order payloads, and AWB retry quotes now use the shared package estimate. Preview and checkout use the same recommended surface courier (or first available surface courier) and rounded freight plus optional COD fee calculation. Shipping-rate requests accept checkout-style `items`; legacy `product_ids` requests remain supported as quantity one per entry.
- `shiprocket/tests.py` — covers a three-unit same-company package and confirms preview/checkout choose the same courier charge.
- `FRONTEND_CHANGES_REACT.md` — documented using the same address, payment method, product IDs, and quantities in the preview and checkout requests.

Verification: implementation reviewed and syntax/diff checks completed. `python manage.py test shiprocket.tests` discovered 10 tests but could not start the test database because MySQL at localhost is unavailable (connection timed out). Shiprocket can return different live quotes between separate requests if availability or pricing changes; checkout remains the amount used for Razorpay.

## Previous iteration: 9 — Separate frontend handoffs (2026-12-23)

Goal: provide framework-specific integration notes for the React buyer website and Flutter admin app.

Files changed:
- `FRONTEND_CHANGES_REACT.md` — buyer checkout, Razorpay verification, checkout status and UI states.
- `FRONTEND_CHANGES_FLUTTER_ADMIN.md` — admin order review, Shiprocket order creation, AWB assignment and security requirements.
- `CHANGES.md` — tracks this documentation iteration.

Behaviour impact: documentation only. No API code, migrations, or environment variables changed.

Verification: endpoint paths and request fields checked against current Django routes/views. The latest 9 Shiprocket tests passed before these documents were added. No deployment.

AUDIT items resolved: none.
PROJECT_MAIN.md sections updated: none; stable flow is already documented.

Remaining: forward each handoff to its respective developer; verify the updated Shiprocket invoice/label with the remaining test order. Backend order/payment/admin gate remains undeployed.
