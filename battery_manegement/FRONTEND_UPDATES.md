# Frontend update — what changed in the backend (2027-01-02)

Single frontend document. **Start with section A: a to-do list for each of your four apps** — React website, Flutter **web** admin panel (Admin, Support and Marketing-partner logins), Flutter **web** company admin panel (company login only), Flutter e-commerce app. Sections 1-5 are the detailed reference (every changed URL, new responses, test list) and section 6 is the base checkout/admin flow. Deploy the backend and run its migrations before testing against a real server.

Every protected call needs `Authorization: Bearer <access_token>` and `Content-Type: application/json`.

## A. What each app must do

**What changed in one paragraph:** the backend used to leave about half of its API open with no login. Those endpoints are now locked: *admin tools need an admin token*, *a user's own data needs that user's token*, and a few flows (checkout stock, refunds, payment webhook, auto shipment) behave differently. Login, sign-up, product/property/company browsing and the location/marketplace dropdowns are still public and unchanged.

**Rules for every app**
1. **Send the token on every call that concerns a user's data**, even if a URL still works without it today — more endpoints are being locked (see "Coming next" at the end of A).
2. **Handle these responses everywhere:** `401` → token missing/expired → refresh with `accounts/refresh-token/`, else send to login. `403` → "you are not allowed" → show the backend `message`, do not retry. `409` → conflict (stock, already done, expired checkout) → show the `message`. `429` → too many requests → wait and debounce. Never show raw errors.
3. **Plan for load.** Under heavy traffic the server may answer `502`/`503`/`504` or `429`. Retry only safe reads (GET-like list/detail calls) with exponential backoff (1s, 2s, 4s, max 3 tries). **Never auto-retry** payment, checkout, cancel or any create call — check the order/payment status first (`checkout-detail`) to avoid duplicates. Set client timeouts of about 30 s (AI image generation: 120 s) and show a friendly "please try again" message. Big list endpoints will be paginated later; do not assume you always receive every record.
4. **Browser apps (React and both Flutter web panels) need CORS.** Give the backend team the exact production origins (scheme + host + port) of the website, admin panel and company panel so they can be listed in `CORS_ALLOWED_ORIGINS`; the server refuses `allow all origins` in production.
5. **Admin URLs are for the admin role only** (Admin login, not Support or Marketing partner). The role must be exactly `Admin` (or Django staff/superuser). The customer app, company panel and website must never call them (they would get 403).

### A1. Flutter web admin panel (Admin, Support and Marketing-partner logins)
**Who logs in how (from the backend code):**
| Login | Endpoint | Token belongs to | Can call admin-only URLs? |
|---|---|---|---|
| Admin | `POST /admin_profile/admin/login/` (role `Admin`) | staff account | **Yes** |
| Support (any non-`Admin` role created in the admin area) | same endpoint | normal, non-staff account | **No — 403 today** (see below) |
| Marketing partner / head | `POST /accounts/login/` (with `role`) | the partner's own account | No — only their own partner data (A5) |

**Support login — no change needed in the app.** Keep the ADMIN / SUPPORT / MARKETING PARTNER dropdown and the same login calls. Access is decided by the user's real role stored on the server (the dropdown choice is not what grants access). Support can **read** the admin lists and counts (enquiry and partner lists, agreement lists, shipments / delivered / return / packing lists, real-estate enquiries). Support gets **403** on anything that changes data or moves money (approve/reject, agreement create/terminate, refunds, labels/manifests/pickups, user and role lists, bank details, master data, AI admin) — hide those buttons for Support and show "You don't have access" on 403. If Support needs more screens, tell the backend team which ones (one line per endpoint). The backend needs the exact Support role name in its `SUPPORT_ROLE_NAMES` setting (default `support`).

**Marketing-partner login — action needed.** A partner now sees only their own data. Screens that listed *all* partners, enquiries or companies (for example `approved-marketing-partners/list`, `enquiry_list`) return 403 for a partner; use the partner-scoped endpoints in A5 instead.

**Flutter web specifics.** A browser app is subject to CORS: the backend must have your admin, company and website origins in `CORS_ALLOWED_ORIGINS` (and `CSRF_TRUSTED_ORIGINS`), otherwise every call fails in the browser with a network/CORS error even though the API works in Postman. Agreement/label/manifest PDFs come back from a **POST** with the Bearer token, so download the bytes (`responseType: bytes`) and open them as a blob/download — you cannot just open the URL in a new tab.
- **Log in again.** After the update every admin and Support user must sign in again (`admin_profile/admin/login/`, same request/response plus `user.account_user_id`). Store and use the new token. If login returns **409**, the admin's email is also a customer account: tell the owner to change one of them.
- **Send the admin token on all of these** (they were public; now 401/403 without it):
  - Users/roles data: `accounts/users/`, `admin_profile/admins/`, `admin_profile/admin/create/`.
  - Product and payment moderation: `product/approve/`, reject, approve/reject product update, `payment/payment-setting/create/`, `payment-setting/company-registration/update/`.
  - Shipping operations: `shipping/order/manual-delivered/`, `generate-label`, `generate-manifest`, `download-manifest`, `pickup-request`, `cancel-pickup`, `return-order/create-shipment/`; lists `shipments/list/`, `delivered-products/list/`, `prepaid-cancelled-orders/`, `return-order/shiprocket-list/`, `packing-material-enquiry/list/`.
  - Enquiries/partners: `enquiry/enquiry/approve-reject/`, `partner/reject/`, `enquiry/send-to-company/`, and every all-records list/count (`enquiry_list`, `uenquiry_list`, `latest-*`, `marketing-partners/list`, `marketing-heads/list`, `approved-marketing-partners/list|count`, delivered/completed/dispatched lists, `enquiry-count`, `paid_unpaid_count`, `company-product-enquiries`).
  - Agreements: company and marketing-partner agreement `list`, `create`, `approve/reject`, `terminate`.
  - Master data: `state/*` create/update/delete, `olx/*` create/update (plans, pricing, categories, subcategories, attributes, settings, communication plans/settings).
  - AI and real estate: `AI/admin/*`, AI image plan create/update/deactivate, AI image cleanup preview/execute, `accounts/test-fcm-notification/`, `real_estate` approve/amenity/builder/channel-partner/commission/subscription-setting create, `property-enquiry/assign/`, `real_estate/enquiries/` and `enquiries/filter/`.
- **New screen: Refunds** (section 3.4): list cancelled/returned paid PREPAID orders and refund each with one admin action.
- **Order fulfilment changes** (3.1-3.3): create-Shiprocket-order and assign-AWB are now double-tap safe (treat 409 / `already_assigned` as "done"); AWB fallback failures return reasons to show; with auto-create enabled, paid PREPAID orders may already be `CONFIRMED` (read `stage`, do not hard-code "awaiting admin").
- `enquiries/filter/` returns a server error for everyone (existing backend bug, logged) — do not build a screen on it yet.

### A2. Flutter web company admin panel (company login only)
- Sign in as the company owner and send **that token on every call**. What a company owner may do now: cancel **their own** orders, view courier rates and track shipments **for their own orders**, see **their own** enquiry counts (`company-wise-enquiry_complete-count`, `company-wise-product-enquiry-count` with their own `company_id`), download **their own** agreement PDF, use the `My...` agreement endpoints and sign agreements. Another company's id → `403`.
- **Stop calling** the now admin-only URLs from this panel (you would get 403): label, manifest, pickup, cancel-pickup, manual-delivered, return-shipment creation, all-orders/delivered/return lists, all-enquiry lists, agreement `list`/`create`/`approve`/`terminate`. Use your own company-scoped screens (`company-return-orders`, `My...` lists) or ask the backend team for a company-scoped version if you need one.
- **Stock matters now.** A product with stock 0 cannot be bought, and stock is reserved when a buyer checks out and released on cancel/expiry. Make sure companies can set stock on the product form; show low stock.
- Order statuses: a paid PREPAID order may reach `CONFIRMED` automatically (no admin wait) when the server setting is on.
- **Coming next — send the token now** on: product create (`product/api/products/create/`), `product-active-inactive`, `approved_product_delete`, supplier create/update/delete, company soft-delete/restore, unit soft-delete. These will require login + owner (or admin).

### A3. Flutter e-commerce app (buyer)
- **Login required before shipping estimates and checkout.** `shipping/shipping-rates/` needs the buyer token (guests get 401 — ask them to log in or save an address first) and only accepts the buyer's own `address_id` (else 404); max 30 calls/min (429), so debounce. The pincode-only estimate (`shipping/api/shiprocket/shipping-rates/`) stays public but is also limited to 30/min.
- **Checkout can return 409 (insufficient stock)** — show the message, cap the quantity at `available_stock` (2.1). Unpaid PREPAID checkouts **expire after about 60 minutes** and `razorpay/create-order/` then returns 409 (2.1b) — send the buyer back to the cart.
- **Payment:** unchanged request flow, but the server also records payment from Razorpay's webhook, so after any payment attempt (or returning to an order) refresh `shipping/checkout-detail/` and trust its `payment_status` (2.3). After payment the order may be `CONFIRMED` already or "awaiting confirmation" — read `stage` (2.1c).
- **Cancel** (`shipping/cancel-order/`): send the token; `upi_id` required for PREPAID; money is **not** returned automatically — show "Refund pending" until an admin refunds (2.2, 3.4).
- **Tracking:** `shipping/track-shipment/` now needs the token and works only for the buyer's own shipment (403 otherwise).
- **Sign-up** (`accounts/register/`): you may not send the Admin role; it is rejected (400). Send the normal customer role as before.
- `olx/enquiries/` (my marketplace enquiries) needs the token.

### A4. React website
- Everything in A3 for the buyer flows (login before `shipping-rates`, 409 stock, expiry, cancel, track, refresh `checkout-detail`, sign-up role).
- **Partner sign-up:** `enquiry/partner/complete-registration/` now returns 400 `This role cannot be assigned through registration.` if the role is Admin. Send the partner role you already use.
- **Still public and unchanged:** login, OTP, product/category/brand/unit lists, company lists, property lists/detail, state/district/taluka dropdowns, olx listings/plans/categories, referral links, enquiry and contact-us forms.
- **Company pages:** the public company endpoints currently return every company field (email, phone, GST, PAN). Do not display or depend on fields beyond name, logo, description, address, website/social links — these will be removed from the public response soon.
- Do not call any admin URL from the website.

### A5. Marketing-partner login inside the admin web panel
(These screens live in the same Flutter web admin project as A1; the partner signs in with `accounts/login/`.)
- Partner must be logged in with **their own account** for: `enquiry/bank-details/create|update/`, `retrieve-bank-details/`, `commission/marketing-partner/wallet/`, `marketing-partner/order-commission/`, `enquiry/partner-companies/`, `enquiry/referred-partners/`. Another partner's id → `403`. (An admin may pass any partner id.) The partner record must be linked to a login (`MarketingPartner.user`) — the backend team must check this for existing partners.
- Bank-details update can no longer move the record to another partner (ignores `marketing_partner`).
- The wallet screen used to crash with a 500; it now returns data.
- `enquiry/approved-marketing-partners/list|count` are admin-only now; a partner app must not call them.

### Coming next (plan for it now)
More endpoints will require a login or admin token in the next releases (details in `AUDIT.md`, "Review of the remaining 134 public endpoints"): product create/delete/active-inactive, company and supplier changes, roles and subscription plans, businessman bulk-email, contact-us/loan/unpaid-company lists, and the company detail endpoints (fewer public fields). OTP/password-reset calls will get rate limits (429) — add a resend timer and disable the button while a request is pending.

## 1. Breaking changes (update your app or it will fail)

| Endpoint | Before | Now | What to do |
|---|---|---|---|
| `POST /shipping/shipping-rates/` | Public | **Login required (401 without token)**. `address_id` must belong to the logged-in user (else 404 "Address not found."). Max 30 requests/min per user (429). | Send the buyer token. Guests can no longer get an estimate: ask them to log in / save an address first. Debounce calls; handle 429. |
| `POST /order/shipping-rates/` (old route) | Public | Same rules as above | Only if you still use this old route. Prefer `/shipping/shipping-rates/`. |
| `POST /shipping/cancel-order/` | Public | **Login required.** Only the buyer, the seller company's owner, or an admin (else 403 `"You are not allowed to cancel this order."`) | Send the token on every cancel. |
| `POST /shipping/order-courier-rates/` | Any logged-in user | Only buyer / company owner / admin (else 403 `"You are not allowed to view rates for this order."`) | Handle 403. |
| `POST /shipping/multi-company-checkout/` | — | **New 409 when stock is short** (see section 2) | Show the message; let the buyer reduce the quantity. |
| `GET /order/test-shiprocket/` | Public | **Removed (404)** | Do not call it. |
| `POST /admin_profile/admin/login/` | Token for the wrong account | Same request/response (+ `user.account_user_id`); tokens now belong to the admin's own account. **409** if the admin's email is also a customer account. | Admins log in again (3.5). |
| `POST /admin_profile/admin/create/` | Public | **Admin token required** (401/403; 409 if email belongs to a customer) | Call it only from the logged-in admin app. |
| `POST /accounts/users/`, `POST /admin_profile/admins/` | Public (all users' email/phone) | **Admin token required** | Admin panel only. |
| `/product/approve/`, reject product, approve/reject product update | Public | **Admin token required** | Admin panel only. |
| `payment/payment-setting/create/`, `payment/payment-setting/company-registration/update/` | Public | **Admin token required** | Admin panel only. |
| `AI/image-generation/admin/cleanup/preview/` and `.../execute/` | Public | **Admin token required** | Admin panel only. |
| `AI/admin/*` (dashboard, analytics, usage, settings, conversations, messages), `AI/image-generation/plans/create`, `update`, `deactivate`, `accounts/test-fcm-notification/`, `real_estate/properties/approve/`, `amenity/create/`, `builder/create/`, `property-enquiry/assign/`, `property-subscription-setting/create/`, `real-estate/channel-partner/create/`, `real-estate/property-commission/create/`, `real_estate/enquiries/`, `enquiries/filter/` | Public | **Admin token required** | Admin app only. |
| `real_estate/property-update/` | Public | **Login required**; only the property's agent, its marketing partner or an admin (else 403) | Send the token. |
| `state/`: `state_create/update/delete`, `distict_create/update/delete`, `taluka_create/update/delete`, `village_create`, `api/villages/delete`; `olx/`: attribute, category and subcategory create, subcategory delete, plan create, pricing create, settings create/update, `bazaar-communication-plans/create` and `update`, `bazaar-communication-settings/update` | Public | **Admin token required** | Admin app only. Dropdown/list reads are unchanged and still public. |
| `POST /olx/enquiries/` | Public (failed with a 500 when anonymous) | **Login required** | Send the user's token. |
| `enquiry/enquiry/approve-reject/`, `enquiry/partner/reject/`, `enquiry/enquiry/send-to-company/`, `agreement/company-agreement/create/`, `approve/reject/`, `terminate/`, and the same three under `marketing-partner-agreement/` | Public | **Admin token required** | Admin app only. Company/partner *sign* endpoints are unchanged. |
| `enquiry_list`, `uenquiry_list`, `latest-enquiries`, `latest-uenquiries`, `enquiry/approved-list`, `company-product-enquiries`, `marketing-partners/list`, `marketing-heads/list`, `approved-marketing-partners/list` and `/count`, `product-enquiry-delivered-list` and `-delivered-all-list`, `product-enquiry/completed-all-list`, `product-enquiry/dispatched-all-list`, `enquiry-count`, `product-enquiry-complete-count`, `product-enquiry/paid_unpaid_count`, `agreement/company-agreement/list`, `agreement/marketing-partner-agreement/list` | Public (all records) | **Admin token required** | Admin app only. Companies/partners use their own screens (`My...` agreement endpoints). |
| `company-wise-enquiry_complete-count`, `company-wise-product-enquiry-count`, `partner-companies`, `referred-partners`, `agreement/company-agreement/download`, `agreement/marketing-partner-agreement/download` | Public | **Login required**; only that company's owner / partner (or an admin), else 403 | Send the token. `agreement/sample/download` (blank sample) stays public. |
| `enquiry/bank-details/create/`, `bank-details/update/`, `retrieve-bank-details/`, `commission/marketing-partner/wallet/`, `marketing-partner/order-commission/` | Public | **Login required**; only that marketing partner's own login or an admin (else 403) | Send the partner's token; an admin may pass any partner id. The wallet screen now returns data instead of a 500. |
| `shipping/order/manual-delivered/`, `generate-label`, `generate-manifest`, `download-manifest`, `pickup-request`, `cancel-pickup`, `return-order/create-shipment/` | Public | **Admin token required** | Admin app only. |
| `shipping/shipments/list/`, `delivered-products/list/`, `prepaid-cancelled-orders/`, `return-order/shiprocket-list/`, `packing-material-enquiry/list/` | Public (all orders) | **Admin token required** | Admin app only; customer/company apps must not call them. |
| `POST /shipping/track-shipment/` | Public | **Login required**; only the buyer, the seller company's owner or an admin (else 403) | Send the token; show a friendly message on 403. |
| `POST /shipping/api/shiprocket/shipping-rates/` (pincode estimate) | Public | Still public, now limited to 30 requests/min (429) | Debounce the calls; handle 429. |
| `POST /commission/shiprocket/delivery-webhook/` | Public | Needs the Shiprocket `x-api-key` token **or** an admin token | Only if your admin app calls it: send the admin token. |

## 2. Buyer flows (React website and Flutter e-commerce app)

### 2.1 Checkout can fail with 409 (insufficient stock)
`POST /shipping/multi-company-checkout/` now reserves stock when the checkout is created (COD and PREPAID).

```json
HTTP 409
{
  "success": false,
  "message": "Insufficient stock for Battery A1. Available: 1.",
  "product_id": 73,
  "available_stock": 1
}
```
- Nothing is created and no stock is taken when this happens (all-or-nothing).
- Show `message`; cap that item's quantity at `available_stock` (0 = remove it) and let the buyer retry.
- Products whose stock is 0 cannot be bought. If a product shows as sold out unexpectedly, the company must set its stock.
- Success response (201) is unchanged.

### 2.1b Unpaid PREPAID checkouts expire
After the time limit (default 60 minutes, set by the server) an unpaid PREPAID checkout is cancelled automatically and its stock is released. `POST /payment/razorpay/create-order/` for such a checkout returns **409** `"This checkout has expired or was cancelled. Please place the order again."` — send the buyer back to the cart to checkout again. Show a countdown/reminder if you like; pay within the hour.

### 2.1c Paid PREPAID orders may be confirmed automatically
When the server enables auto-create, a paid PREPAID order no longer waits for an admin: its status becomes `CONFIRMED` right after payment (a Shiprocket order exists, no courier/AWB yet). In the `verify-payment` response each child order's `shipping` item then has `stage: "SHIPROCKET_ORDER_CREATED"` instead of `"AWAITING_ADMIN_CONFIRMATION"`. Do not hard-code the waiting message; read `stage`. COD orders still wait for admin confirmation. If Shiprocket was busy the order stays `PENDING` and the admin confirms it manually as before. **Admin app:** confirmed orders from auto-create show `admin_confirmed: true` with no confirming admin; go straight to Assign AWB.

### 2.2 Cancelling an order
```http
POST /shipping/cancel-order/
{ "order_id": 70, "upi_id": "name@bank" }
```
- `upi_id` is required only for PREPAID orders (format `name@bank`); ignore it for COD.
- Needs the token (buyer, company owner or admin). Success (200): `{ "success": true, "message": "Order cancelled successfully.", "data": { order_id, order_number, order_status, refund_amount, refund_status, shiprocket_cancelled, ... } }`.
- Cancelling returns the reserved stock automatically. There is still **no automatic refund** — `refund_status` is informational; do not tell the buyer the money is back.
- Errors: 400 (already delivered/cancelled, bad UPI), 403 (not your order), 404, 502 (Shiprocket problem — order not cancelled, safe to retry).

### 2.3 Payment is now recorded even if the buyer closes the tab
The server receives Razorpay's webhook, so a paid checkout becomes `payment_status: true` without your `verify-payment` call. Keep calling `verify-payment` as before (nothing changed there), but:
- On returning to an order screen, always refresh with `POST /shipping/checkout-detail/` and trust `payment_status` from it.
- If the buyer says they paid but the UI shows unpaid, refresh `checkout-detail` once or twice (webhook can take a few seconds) before showing an error. Never create a second Razorpay order for a checkout that is already paid (`create-order` returns 400 "Payment already completed.").
- The payment webhook needs the Razorpay dashboard setup listed in the backend `CHANGES.md`; until it is done, behaviour is as before.

### 2.4 Shipping price consistency
The `items` + `payment_method` + `address_id` you send to `shipping-rates` must be identical to checkout. Charges are surface-courier only and identical between preview and checkout (unchanged from the last handoff). The amount to pay always comes from the checkout/create-order response, never computed in React.

## 3. Flutter admin panel (details)

### 3.1 Create Shiprocket order — `POST /shipping/shiprocket-create-order/` `{ "order_id": <child order id> }`
- Now safe against double taps. A repeated call for the same order returns **409** (`"Order is already admin-confirmed."` or `"A Shiprocket shipment already exists for this order. Reconcile it instead of creating another."`). Treat 409 as "already done / needs manual reconcile", not as a retry case. Disable the button while the request runs; the call can take up to ~30 s.

### 3.2 Assign AWB — `POST /shipping/assign-awb/` `{ "shipment_id": "<id>" }`
- **Idempotent:** if the shipment already has an AWB it returns 200 immediately with `"already_assigned": true` and the existing `awb_code` (no Shiprocket call). Show it as success.
```json
{ "success": true, "message": "AWB is already assigned for this shipment.",
  "already_assigned": true, "awb_code": "AWB123",
  "order": { "order_id": 70, "order_number": "QNX...", "courier_id": 11, "courier_name": "..." } }
```
- **Fallback courier is stricter.** If the quoted courier fails, the backend only tries *surface* couriers that cost no more than what the buyer paid, cheapest first. If none qualifies you get 400 `"AWB assignment failed."` with `fallback_attempts` explaining each skipped courier:
```json
"fallback_attempts": [
  { "courier_id": 2, "courier_name": "Air", "skipped": "not a surface courier" },
  { "courier_id": 3, "courier_name": "Dear", "skipped": "charge 80.00 is above the allowed shipping charge 50.00" }
]
```
  Show these reasons to the admin. They can retry later (rates change) or assign manually in the Shiprocket panel; a higher allowance is a backend setting (`SHIPROCKET_AWB_FALLBACK_MAX_EXTRA_CHARGE`).
- Double taps are safe (the row is locked); the second request waits, then gets the "already assigned" response. Use a loading state — it can take up to ~30 s per attempt.

### 3.3 Cancel — `POST /shipping/cancel-order/`
Admins can cancel any order (token required, same request as 2.2). A cancelled order gives its reserved stock back.

### 3.4 Refunds (admin) — new
Cancelling a paid PREPAID order does **not** refund automatically. Add a *Refunds* screen for admins:
- `POST /payment/razorpay/refunds/` (optional `{"status": "pending|processed|failed"}`) → `data.awaiting_refund[]` (cancelled or returned paid PREPAID orders needing a refund: `order_id, order_number, amount, upi_id`) and `data.refunds[]` (history: `status, amount, reason, razorpay_refund_id, error`).
- `POST /payment/razorpay/refund/` `{"order_id": 70, "reason": "buyer cancelled"}` → 201 `{data: {refund_id, razorpay_refund_id, amount, status}}`; `status` is `processed` or `pending` (bank takes a few days). Confirm with the admin first: it moves real money, full order amount, back to the buyer's original payment method.
- Errors: 403 not admin, 400 (not a paid PREPAID order / Razorpay rejected), 409 (order not cancelled, or already refunded/pending), 502 (Razorpay did not confirm — tell the admin to check the Razorpay dashboard before retrying; do not auto-retry).
- Orders in status `CANCELLED` **or `RETURNED`** can be refunded (a returned order is one whose goods came back after delivery). Refunding a delivered-then-returned order also takes back the company / partner / platform commission automatically once the refund is processed; a company wallet can then show a negative balance if it was already paid out — show it as-is.
- Buyer side: show a cancelled paid order as "Refund pending" until an admin refunds it; there is no buyer API for refund status yet.

### 3.5 Admin login and creating admins (Flutter admin / admin panel)
- `POST /admin_profile/admin/login/` — same request and response, plus `user.account_user_id`. The access/refresh tokens now belong to the admin's own account, so admin-only endpoints (AI cleanup, refunds, Shiprocket admin, commission webhook) accept them. **Everyone must log in again after the server update**; old tokens will be rejected or mis-resolved. If login returns **409**, the admin's email is also used by a customer account: tell the developer.
- Admins with a role other than `Admin` can still log in but are not treated as platform admins (they will get 403 on admin-only endpoints).
- `POST /admin_profile/admin/create/` now needs `Authorization: Bearer <admin access token>` (401/403 otherwise; 409 if the email belongs to a customer). Send the token from the logged-in admin.

### 3.6 Admin-only lists and settings
- **User lists are admin-only:** `POST /accounts/users/` and `POST /admin_profile/admins/` now need an admin token (401/403 otherwise). Customer/company apps must not call them; use them only from the admin panel after admin login.

### 3.7 Admin-only actions (product moderation, prices, AI cleanup)
- **Admin-only now:** approve/reject product (`/product/approve/`, reject, approve/reject product update) and the payment price endpoints (`payment-setting/create/`, `payment-setting/company-registration/update/`). Send the admin access token; others get 401/403. The same applies to the AI image cleanup preview/execute endpoints (`AI/image-generation/admin/cleanup/...`). Call them only from the admin panel.

## 4. Things that did NOT change
`multi-company-checkout` request/201 response, `razorpay/create-order/`, `razorpay/verify-payment/`, `checkout-detail`, `ship-orders/` request shapes and admin-role rules (staff, superuser, or role `Admin`).

## 5. Please test
0. Admin: log in again, then open a screen that calls an admin-only endpoint (user list, product approve, refunds list) — it must work; a customer token on the same URL must give 403.
1. Log out → `shipping-rates` returns 401 and your UI prompts login.
2. Add more quantity than stock → 409 message appears; reduce and succeed.
3. Pay, close the tab right after Razorpay success, reopen → `checkout-detail` shows paid (needs the webhook configured on the server).
4. Cancel as buyer, as another user (expect 403), and as admin.
5. Admin: tap create-order twice, tap assign-awb twice → second is a clean 409 / `already_assigned`.
6. Admin: cancel a paid PREPAID order, find it under *awaiting refund*, refund it (test mode), and check `status` becomes `processed`/`pending` and a second tap gives 409.
7. Buyer: leave a PREPAID checkout unpaid past the time limit → `razorpay/create-order/` gives 409 "expired"; place the order again.

## 6. Base flow reference (unchanged endpoints)

Base URL is the configured API host. Every call: `Authorization: Bearer <access_token>`, `Content-Type: application/json`.

### 6.1 Buyer (React): preview, checkout, payment, status
1. **Preview shipping** — `POST /shipping/shipping-rates/` `{ "address_id": 16, "payment_method": "PREPAID", "items": [{ "product_id": 73, "quantity": 2 }, { "product_id": 61, "quantity": 1 }] }`. Needs the buyer token; use exactly the same address, payment method, product ids and quantities at checkout. (`product_ids` is still accepted for legacy callers but ignores quantities.)
2. **Create checkout** — `POST /shipping/multi-company-checkout/` with the same body. One child order per seller company, each with its own pickup quote. Render the returned decimal strings; keep `checkout_id` (not only one `order_id`). Response `data`: `checkout_id, checkout_number, payment_method, subtotal, shipping_charge, total_amount, payment_status, orders[]` where each order has `order_id, order_number, company, pickup_location, subtotal, shipping_charge, total_amount, items[{product_id, name, quantity}]`. On an error (address not found, inactive product, incomplete pickup details, no courier, **409 stock**) show the backend `message` and do not go to payment.
3. **COD** — send `"payment_method": "COD"`. Only local child orders are created; there is no Razorpay step. Show "awaiting confirmation" until an admin processes it.
4. **PREPAID payment** — `POST /payment/razorpay/create-order/` `{ "checkout_id": 2 }`. Open Razorpay only after success, using `data.key_id`, `data.razorpay_order_id` (as `order_id`), `data.amount` (**paise**, not `amount_rupees`) and `data.currency`. Never compute the amount in React.
5. **Verify** — after Razorpay's success callback: `POST /payment/razorpay/verify-payment/` `{ "checkout_id": 2, "razorpay_order_id": "...", "razorpay_payment_id": "...", "razorpay_signature": "..." }`. Only treat the payment as done after this responds (the server validates the signature and fetches the captured payment). The response has `payment_status` and per-order `shipping` (see 2.1c: waiting for admin, or Shiprocket order already created).
6. **Refresh status** — `POST /shipping/checkout-detail/` `{ "checkout_id": 2 }` after payment and whenever the buyer reopens the order: payment status, each child order with `admin_confirmed`, `admin_confirmed_at`, `status`, items/totals, and shipment/AWB/tracking when they exist.
- UI rules: show each seller as its own order/shipment group; format backend amounts as INR without recomputing; disable duplicate payment submits while create-order/verify is pending; on Razorpay dismissal/failure keep the checkout unpaid and let the buyer retry `create-order`; show "Paid - awaiting confirmation" until `checkout-detail` reports progress; handle 400/404/409/502 with the backend `message` and keep per-company detail. Do not present the Shiprocket document as a final seller tax invoice (invoice amounts are still being verified).

### 6.2 Admin (Flutter): review and fulfil
1. **Load orders** — `POST /shipping/ship-orders/` `{}`: COD orders and paid PREPAID orders, per company child order (payment method/status, company, items, buyer address, pickup and delivery pincode, totals, `admin_confirmed`, existing shipment). Unpaid PREPAID orders cannot be confirmed.
2. **Create the Shiprocket order per child** — `POST /shipping/shiprocket-create-order/` `{ "order_id": <child id> }`, once per company order (two companies = two calls). Records the admin confirmation; read `shiprocket_response.shipment_id`. It sends all items (quantity, stored price, GST/HSN where available, shipping charge, COD amount). With auto-create on (2.1c) PREPAID orders may already be confirmed.
3. **Assign AWB** — `POST /shipping/assign-awb/` `{ "shipment_id": "<id>" }` per shipment (blocked until the order is admin-confirmed). Show the result per company; on failure show `stage`/reason and allow a retry; do not mark a shipment ready without an AWB.
4. **Check the buyer-visible state** with `POST /shipping/checkout-detail/`.
- Rules: these calls need an admin token (staff, superuser or role `Admin`; others get 403); a PREPAID child needs `payment_status: true`; keep every child order's status separate (own pickup and shipment). Refunds and commission reversal are handled by the admin endpoints in 3.4.

