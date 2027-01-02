# QNX Mart B2B — PROJECT_MAIN.md

> **Single source of truth.** Read this + `CHANGES.md` before any task; open source files only for the area you touch.
> Update this file when architecture/behaviour changes (see "Maintenance rules" at the bottom).
> Last architecture review: 2026-12-18. Verification pass: 2026-12-19 (no application code changed). Findings and check limits: `AUDIT.md`.

## 1. What this is
Django 5.2 + Django REST Framework **JSON API backend** (no frontend in repo) for **QNX Mart B2B**, a multi-vendor marketplace:
- **Companies** (battery/product makers) register (paid via Razorpay), list **Products**, get approved by admin, sign **agreements**.
- **Buyers** browse/search/cart/order; **Shiprocket** handles shipping/returns/replacements.
- **Marketing partners** refer companies/products and earn **commission** into wallets (credited after delivery).
- Side verticals: **OLX-style "Bazaar"** classifieds (`olx`), **Real estate** listings + chatbot (`real_estate`), **Loans** enquiries, **Franchises**, **AI** (chatbot, PDF extraction, AI image generation, paid credits), **Businessman** cold-email CSV tool.
- Integrations: Razorpay, Shiprocket, AWS S3, Firebase FCM, WATI WhatsApp, Gemini/OpenAI/Ollama, Cloudflare image AI, Google Maps, SMTP email, Redis.

Size: ~57k lines Python, 22 apps, ~440 APIView classes. Mobile/web clients are separate (not here).

## 2. Stack & run
| Item | Value |
|---|---|
| Python/Django | Python 3.12 (Dockerfile), Django 5.2.11, DRF 3.16, simplejwt 5.5 |
| DB | **MySQL** (`mysqlclient`); `db.sqlite3` is an empty leftover |
| Cache/session | Redis via `django_redis` (`REDIS_URL`); sessions in cache |
| Auth | JWT Bearer (`JWTAuthentication`), custom user `accounts.User` |
| Files | AWS S3 via boto3 (helpers `*/s3_upload.py`); local `media/` for some uploads |
| PDF | `agreement/pdf.py` (weasyprint/xhtml2pdf/reportlab), templates in `agreement/templates` |
| Entry | `manage.py`, project pkg `battery_manegement/` (sic), root urls in `battery_manegement/urls.py` |

Run (Windows PowerShell, from `battery_manegement/`): `..\.venv\Scripts\activate` → `python manage.py migrate` → `python manage.py runserver`. Needs MySQL + Redis running and `.env` filled (copy `.env.example`).
Cron-style commands (must be scheduled externally): `python manage.py expire_products` (deactivate expired Products), `olx/commands/expire_bazaar_listings.py` (**not under `management/commands`, so `manage.py` cannot run it as-is** — see AUDIT).
Docker: `docker-compose.yml` is a **dev-only** file (runserver; inconsistent ports, no Redis) — do not deploy it. For production use the `Dockerfile` (gunicorn) and the load-balanced reference stack `docker-compose.scale.yml` (section 2b).

### 2b. Scaling & deployment (load balancing)
**Target design** (reference files are in the repo, **not yet verified on a live Docker host — test in staging**):
`clients (React / Flutter) → TLS + CDN/WAF (ALB, Cloudflare) → nginx (least-connections, rate limits, static) → N identical stateless web containers (gunicorn gthread) → MySQL (primary, later + read replica) and Redis`. Files: `gunicorn.conf.py`, `deploy/nginx.conf`, `deploy/proxy_params.conf`, `docker-compose.scale.yml`, `Dockerfile` (gunicorn CMD + healthcheck).
- **Stateless web tier:** auth is JWT, files go to S3, sessions/throttles/token cache are in Redis, so any instance can serve any request and instances can be added/removed freely (`docker compose -f docker-compose.scale.yml up -d --scale web=N`).
- **Health checks** (public, no login): `GET /health/` liveness (no DB), `GET /health/ready/` readiness (DB + cache, 503 if either is down). Point the load balancer at `/health/ready/`; add the LB/internal host to `DJANGO_ALLOWED_HOSTS` or send the public `Host` header.
- **Run once, not per instance:** `migrate` and `collectstatic` (the `release` service) and the cron commands `expire_unpaid_checkouts` + `expire_products` (the single `scheduler` service). Running them on every replica would duplicate work.
- **Connection budget:** MySQL connections in use ≈ servers × workers × threads (with `DB_CONN_MAX_AGE` > 0). Default 8 workers × 4 threads = 32 per server; keep the total under MySQL `max_connections` (compose sets 300).
- **Rate limiting** for login/OTP/reset is in nginx (10/min per IP, burst 5) and a general 20 req/s per IP; tune both. Payment/Shiprocket webhooks pass through the general limit only.
- **Not done yet (needs owner approval, in priority order):** (1) move slow work out of requests into a queue (AI image generation runs for minutes inside a request; WhatsApp/email sends and Shiprocket calls are synchronous) — Celery/RQ + Redis; (2) paginate the ~27 unpaginated `.all()` list endpoints and add DB indexes after checking slow queries; (3) MySQL read replica + `DATABASE_ROUTERS`; (4) serve media/static from S3 + CDN; (5) Sentry/metrics and autoscaling rules; (6) load test (k6/Locust) to replace the sizing guesses above with measured numbers.
- Reverse-proxy env vars: `BEHIND_PROXY=True` (trusts `X-Forwarded-Proto/Host`). Tuning env vars: `WEB_CONCURRENCY`, `GUNICORN_THREADS`, `GUNICORN_TIMEOUT` (keep ≤ nginx `proxy_read_timeout`), `GUNICORN_KEEPALIVE`, `GUNICORN_MAX_REQUESTS`, `DB_CONN_MAX_AGE`, `DB_CONNECT_TIMEOUT`, `REDIS_MAX_CONNECTIONS`, `REDIS_CONNECT_TIMEOUT`, `REDIS_SOCKET_TIMEOUT`, `REDIS_IGNORE_EXCEPTIONS` (default off), `LOG_LEVEL`.

### Environment (`settings.py`, names only — never commit values)
`DJANGO_ENV` (local|production; production enforces DEBUG off, strict hosts/CORS), `DJANGO_SECRET_KEY` (required), `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `CORS_*`, `CSRF_TRUSTED_ORIGINS`, `DB_*`, `EMAIL_*`, `GOOGLE_MAPS_API_KEY`, `FIELD_ENCRYPTION_KEY`, `AWS_*`, `OPENAI_API_KEY`, `JWT_ACCESS_TOKEN_MINUTES`(1440 default) / `JWT_REFRESH_TOKEN_DAYS`(7), `RAZORPAY_KEY_ID/SECRET`, `COMPANY_REGISTRATION_AMOUNT`, `SHIPROCKET_*` (+ `SHIPROCKET_WEBHOOK_TOKEN`), `REDIS_URL`, `FIREBASE_CREDENTIALS_PATH`, `WATI_API_URL/ACCESS_TOKEN`, `QNX_MART_GST_NUMBER`, `GEMINI_*`, `AI_IMAGE_PROVIDER`(gemini|cloudflare), `CLOUDFLARE_*`, `AI_IMAGE_USE_PRESIGNED_URLS`, `OLLAMA_*`.

## 3. Cross-cutting conventions (how code is written here)
- **Style:** function-light, class-based `APIView`s, almost all `post()` (even for list/read/delete — lists are `POST`). Soft-delete via `is_active`/`flag` booleans rather than real delete.
- **No DRF default permission/throttle** in settings → a view with no `permission_classes` is **public**. Authorisation is per-view (`IsAuthenticated`) and, where present, hand-rolled role checks (`user.role.role_name`). See AUDIT C1.
- **Response shape is inconsistent:** mixes `{status: True/"success", message}`, `{success, message}`, `{error}`. Match the style of the file you edit.
- **Two identity systems:** `accounts.User` (customers, companies, partners, also staff via `role` FK) and `admin_profile.UserAdmin` (separate admin table with own password hash/OTP). Both use `RefreshToken.for_user`. See AUDIT C3. **Admin login (since iteration 33):** `admin_profile/admin/login/` checks the `UserAdmin` password, then issues the JWT for the linked `accounts.User` (`UserAdmin.account`, created on first login by `admin_profile/services.py`; `is_staff` only for role `Admin`), so all `request.user` admin checks work. `admin/create/` needs an admin token. First admin on a fresh DB: in `manage.py shell` create an `admin_Role(role_name='Admin')` and a `UserAdmin` with `set_password(...)`, then log in. **Public endpoints:** about half of all API views are open; `python manage.py list_public_endpoints --output PUBLIC_ENDPOINTS.md` regenerates the grouped review list (`PUBLIC_ENDPOINTS.md`).
- **Roles:** `admin_profile.admin_Role` (`role_name`), linked from both user models.
- **Files:** upload to S3, store key (`*_s3_key`), return URL/presigned URL. Each app has its own near-duplicate `s3_upload.py`.
- **Emails:** inline HTML strings inside views; SMTP via Django `EmailMultiAlternatives`.
- **Notifications:** FCM (`battery_manegement/firebase.py`, `send_fcm_notification`), WhatsApp via WATI (`*/whatsapp.py` in admin_profile, olx, payment, real_estate).
- **Money:** Razorpay order → client pays → server verifies signature with `client.utility.verify_payment_signature` (admin_profile, AI, company, olx, payment, product views). Shipping checkout payments are also recorded server-side by `payment/razorpay/webhook/` (`payment/services/razorpay_webhook.py`, signature via `RAZORPAY_WEBHOOK_SECRET`). Refunds: admin-approved only — `payment/razorpay/refund/` (CANCELLED or RETURNED + paid PREPAID order, full amount, `payment/services/refunds.py`), status kept in sync by the `refund.*` webhook events. When a refund is processed, the order's wallet commission is taken back (`commission/services.py::reverse_commission_for_order`, DEBIT rows, idempotent).
- Large "god" view files: `shiprocket/views.py` (9.4k lines), `real_estate/views.py`, `product/views.py`, `olx/views.py` (4.3–4.7k each), `payment/views.py` (2.8k), `company/views.py` (2.2k). Contain big commented-out legacy blocks — ignore them.
- Tests: effectively none (1 test fn in repo). The 2026-12-19 compile and Django system checks passed; migration-history and database behaviour remain unverified because local MySQL was unreachable.

## 4. App map (URL prefix → app → purpose → key models)
| Prefix | App | Purpose | Key models |
|---|---|---|---|
| `accounts/` | accounts | Email-OTP registration, login (username or email), refresh, forgot/reset password, profile, delete account, Instagram reels, FCM token test | `User`, `EmailOTP`, `InstagramReel`, `FCMToken` |
| `admin_profile/` | admin_profile | Roles CRUD, staff admin accounts+login+OTP, image uploads (banners), customer subscription plans/payments, nearby-places (Google), WhatsApp | `admin_Role`, `UserAdmin`, `OTP`, `UploadImage`, `CustomerSubscription*` |
| `company/` | company | Company profile, registration payment (Razorpay), Shiprocket pickup registration during company creation with a retry validation endpoint, listing/counts, suppliers, soft delete/restore | `Company`, `CompanyImage`, `CompanyPayment`, `suppliers` |
| `product/` | product | Categories/sub-cats/brands/units, product CRUD + admin approve/reject, **update-request approval flow**, variants, images/videos, search/history/favorites/recently viewed, referral links, **boosting plans** (paid) | `Product`, `ProductVariant`, `ProductUpdateRequest`, `ProductBoosting(Plan)`, `Category/SubCategory/Brand/Unit` |
| `state/` | state | Geo hierarchy State→District→Taluka→Village + Shiprocket pincode service | `State/District/Taluka/Village` |
| `offer/` | offer | Offers/discounts and auto-filter | `Offer` |
| `enquiry/` | enquiry | Company/user enquiries, product enquiries (dispatch/deliver/complete lifecycle), **marketing-partner registration/approval**, bank details | `Enquiry`, `Uenquiry`, `ProductEnquiry`, `MarketingPartner`, `BankDetails` |
| `cart/` | cart | Cart items | `CartItem` |
| `branch/` | branch | Company branches | `Branch` |
| `agreement/` | agreement | Company & marketing-partner agreements: generate PDF from HTML templates, sign/approve/terminate, S3 storage | `CompanyAgreement`, `AgreementProduct`, `MarketingPartnerAgreement` |
| `seller/` | seller | Seller profiles | `Seller` |
| `order/` | order | Addresses, orders, order items, Shiprocket order service | `Address`, `Order`, `OrderItem` |
| `franchicies/` | Franchicies (sic) | Franchise plans/applications, referral links | `FranchisePlan`, `Franchise`, `FranchisePlanItem` |
| `payment/` | payment | Razorpay for: payment settings, property subscription, customer subscription, bazaar communication plans; WhatsApp | `PaymentSetting`, `RazorpayPayment`, `RazorpayRefund`, `*SubscriptionPlan/Payment`, `BazaarCommunicationPayment` |
| `contact/` | contact | Contact-us form | `ContactUs` |
| `shipping/` | shiprocket | **Biggest app.** Create shipments, label/manifest/pickup/track/cancel, returns, replacements, packing videos, packing-material enquiries, **Shiprocket webhook** (`shipping-status-callback/`, token header `x-api-key`) | `ShipOrder`, `Shipment`, `ReturnOrder`, `ReplaceOrder`, `PackingVideo`, `PackingMaterialEnquiry*` |
| `olx/` | olx ("Bazaar") | Classifieds: categories/attributes, listings (paid plans, renewal, expiry), enquiries, **buyer-seller chat**, communication-credit subscriptions & usage with contact-info filtering | `BazaarListing`, `BazaarPlan/Pricing`, `BazaarPayment`, `BazaarChat(Message)`, `BazaarCommunication*` |
| `real_estate/` | real_estate | Properties (flat types, floors, pricing slabs, media, docs), builders, amenities, enquiries, **chatbot/lead capture**, channel partners & property commission | `Property`, `Builder`, `ChatbotLead`, `ChatSession/Message`, `RealEstateChannelPartner`, `RealEstateCommissionTransaction`, `PropertyEnquiry` |
| `loan/` | loan | Loan enquiry form | `LoanEnquiry` |
| `AI/` | AI | (a) conversational assistant (intent → domain services Product/RealEstate/ReMart, memory, throttle 30/min), (b) admin analytics/settings, (c) **AI image generation** with credit plans (Razorpay), providers Gemini/Cloudflare, S3 storage + cleanup, (d) PDF→property extraction (`ai_engine`) | `AIConversation`, `AIMessage`, `AIChatSettings`, `AIImageGeneration*` |
| `commission/` | commission | Wallets: company, platform, marketing partner; credited when order **DELIVERED** via webhook | `CompanyWallet`, `PlatformWallet`, `MarketingPartnerWallet` + `*Transaction` |
| `businessman/` | businessman | CSV upload of leads + bulk email sending w/ tracking | `Businessman` |
| `core/` | core | Only holds `expire_products` management command | — |

Duplication to know about: `AI/llm/` and `AI/Documents/llm/` are identical copies (only `AI/llm` is imported by chat service). Several `s3_upload.py` copies. Duplicate class names inside a file (later definition wins): `UserAdminLoginAPIView` (admin_profile/views.py), `LatestApprovedProductAPIView` (product), `CompanyProductEnquiryListAPIView` (enquiry), `State/District/TalukaVillage*` views (state).

## 5. Core business flows
1. **Customer sign-up:** `accounts/send-otp` (email OTP, 5-min expiry in model) → `verify-otp` (marks `EmailOTP.is_verified`) → `register` (requires verified OTP; creates User; emails a welcome mail) → `login` (username or email; returns access+refresh; optional `fcm_token` saved).
2. **Company onboarding:** create company (`company/company/create/`, including pickup latitude/longitude) registers the pickup address with Shiprocket and returns its pickup nickname → Razorpay registration payment (`COMPANY_REGISTRATION_AMOUNT`, verify signature) → agreement (`agreement/…` PDF, admin approval sets `is_agreement_approved`) → can add products. If Shiprocket rejects the pickup address, company creation returns its `company_id` and `/company/pickup/validate/` is used to retry after correcting details. For later pickup edits, `company/company/update/` registers changed details under a deterministic new nickname because the public Shiprocket pickup API doesn't expose editing an existing record; repeating the same update reuses that nickname. Payment verification reuses the saved active nickname; pickup-to-buyer courier serviceability is checked at checkout for each destination.
3. **Product lifecycle:** company creates `Product` (status `pending`) → admin `ApproveProduct`/`Reject` (email to company) → active in catalog. Edits to approved products go through `ProductUpdateRequest` (pending → approve applies `updated_data`). Expiry command deactivates expired products. Optional paid **boosting**.
4. **Order & shipping:** cart → address → checkout/order records. Multi-company checkout creates one child `ShipOrder` per company/pickup. PREPAID payment is verified through Razorpay before admin review; COD skips payment. An authenticated admin/staff member confirms each child through the existing Shiprocket order-creation action, then AWB assignment is permitted. No Shiprocket order/AWB is created before admin confirmation. Labels, manifest, pickup and tracking follow; Shiprocket webhook updates status → returns/replacements flows. Admin rejection/refund handling remains a follow-up requirement. Shiprocket checkout (`shiprocket/stock.py`) reserves `Product.stock_quantity` at creation (409 if short) and releases it once on cancel (`ShipOrder.stock_reserved`). Unpaid PREPAID checkouts are cancelled and their stock released by `manage.py expire_unpaid_checkouts` (schedule it; age from `SHIPROCKET_UNPAID_CHECKOUT_EXPIRY_MINUTES`, default 60); `razorpay/create-order/` returns 409 for an expired checkout. With `SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True`, paid PREPAID orders create their Shiprocket order automatically (`shiprocket/auto_create.py` → `create_shiprocket_order_for_order`, called from verify-payment and the Razorpay webhook); COD and AWB assignment stay admin steps.
5. **Commission:** on DELIVERED, `commission` credits company wallet (net), platform wallet (commission) and, if referred, marketing-partner wallet; wallet transactions are CREDIT/DEBIT ledgers; uses `select_for_update` in `transaction.atomic`. Sale amount and QNX commission are summed over all `ShipOrderItem` rows of the company child order (per-item `AgreementProduct.profit_percentage`, checkout price); legacy orders without items use `order.product`.
6. **Marketing partners:** register via enquiry flow → admin approves/rejects → agreement + bank details → referral links on products/properties/enquiries → commission.
7. **Bazaar (OLX):** user posts `BazaarListing` (plan/payment, expiry, renewal) → buyers enquire/chat; paid communication credits gate contact reveal; `contact_info_filter` strips phone/email from chat when not entitled.
8. **Real estate:** builders/properties (admin approve) → public listing → enquiries/chatbot leads → assigned to marketing partners/channel partners → commission transactions.
9. **AI:** chat (`AI/services/chat.py`: greeting fast-path → regex domain detection → LLM intent → domain DB lookups → LLM answer, history summarised by `memory.py`); image generation consumes purchased credits (`AIImageGenerationCreditTransaction`). **AI image generation notes:** `generate/` is synchronous (no Celery): it waits for Gemini (`GEMINI_IMAGE_MODEL` must be an image-capable model), uploads to private S3 (presigned URLs expire after 1 h), refunds credits for failed images; HTTP 200 for full or partial success (status `PARTIAL`), 502 if all images fail. Set long client/Nginx/Gunicorn timeouts. A new subscription deactivates the previous one (unused credits do not roll over). All its endpoints are POST; `generate/` is multipart.

## 6. Where to look (fast navigation)
- Settings/env: `battery_manegement/settings.py` · root routes: `battery_manegement/urls.py`
- Add/modify an endpoint: `<app>/urls.py` → `<app>/views.py` (class) → `<app>/serializers.py` → `<app>/models.py`
- Payment verification: grep `verify_payment_signature`
- Shiprocket API client: `shiprocket/views.py` helpers, `order/services/shiprocket.py`, `company/shiprocket.py`, `state/services/shiprocket.py` (4 separate clients)
- AI providers: `AI/llm/` (chat), `AI/ai_engine/providers/` (PDF extraction), `AI/image_generation/` (images)
- Emails: inline in views; OTP mail in `accounts/utils.py`
- Migrations: committed per app; some leftover `.pyc` names in `__pycache__` show deleted migrations (e.g. accounts `0014_delete_fcmtoken`) — **model/migration drift risk: run `makemigrations --check` before deploying.**

## 7. Rules for working on this repo (agreed with owner)
1. **Do not change implemented business logic** unless explicitly asked. Prefer additive, minimal, reversible edits; no drive-by refactors.
2. Every change is logged in `CHANGES.md` (see below). Security fixes that alter behaviour (e.g. adding auth) require explicit owner sign-off first because clients may depend on current behaviour.
3. Never print/commit secrets. `.env` is gitignored; `firebase/firebase-service-account.json` is **not** (AUDIT C4).

## 8. Maintenance rules (the doc workflow)
- `PROJECT_MAIN.md` (this): stable architecture. Update only the sections affected (new app/endpoint/model/flow/env var). Keep it factual; edit in place, don't append history.
- `CHANGES.md`: **only the current/latest development iteration.** At the start of each new task, the previous contents are *replaced* (not appended). Long-term memory lives in git history and in this file.
- `AUDIT.md`: living list of known issues; tick/remove items as they are fixed (note in CHANGES.md).
- `CLAUDE.md`: tells the assistant to read just these files first.

