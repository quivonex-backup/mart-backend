# CHANGES.md — current iteration only

## Iteration: 47 — Support role can read the admin lists (2027-01-02)

Goal: the admin web panel has an ADMIN / SUPPORT / MARKETING PARTNER login dropdown. After iterations 32-44, Support users (non-staff accounts) got 403 on every admin-only URL. Fixed without touching the login flow or any screen.

Files changed:
- `admin_profile/permissions.py`: new `is_support_user(user)` and `IsAdminOrSupport` (Admin **or** a role listed in `SUPPORT_ROLE_NAMES`).
- `battery_manegement/settings.py`, `.env.example`: `SUPPORT_ROLE_NAMES` (comma separated, case-insensitive, default `support`). Set it to the exact role name of the Support login if it differs.
- Switched 24 **read-only** views from `IsPlatformAdmin` to `IsAdminOrSupport`: the 17 all-records enquiry/partner lists and counts (`enquiry/views.py`), `company-agreement/list` and `marketing-partner-agreement/list`, `shipments/list`, `delivered-products/list`, `return-order/shiprocket-list`, `packing-material-enquiry/list`, and `real_estate/enquiries/`.
- Still **Admin only** (Support gets 403): everything that changes data or moves money — enquiry/partner approve/reject, agreement create/approve/terminate, refunds, labels/manifests/pickups/manual-delivered, prepaid-cancelled list (UPI IDs), user and role lists, bank details/wallet, master data, AI admin, FCM test.
- `enquiry/tests.py` (+4 tests: Support passes the 24 lists; refused on 10 admin-only views; other roles refused; role name configurable).

Behaviour impact: Support users can load those 24 lists again; nothing else changed. The login endpoint and the role dropdown are untouched (note: `admin_profile/admin/login/` ignores the selected role and uses the user's real role, so access always follows the stored role).
Migrations: none. Env vars: `SUPPORT_ROLE_NAMES` (optional).
Verification: full suite (core … company) — 130 tests OK on SQLite; `manage.py check` clean; no migration drift.
To give Support more later: change that view's `permission_classes` to `[IsAdminOrSupport]` (one line per view).

## Iteration: 46 — Load balancing and scaling foundation (2027-01-02)

Goal: let the backend run as several identical instances behind a load balancer so it does not go down when users increase. Findings that drove this: production had no real web server (Docker ran `runserver`, gunicorn was not installed), MySQL opened a new connection per request, Redis calls could hang a request, some Shiprocket/Razorpay calls had no timeout, no health endpoint, no logging config, no static root.

Files changed:
- `battery_manegement/settings.py` (additive, env-driven): `DATABASES` `CONN_MAX_AGE` (default 60 in production, 0 locally), `CONN_HEALTH_CHECKS`, `connect_timeout`; Redis `max_connections`, socket connect/read timeouts (2 s), `IGNORE_EXCEPTIONS` (default **off**); `STATIC_ROOT`; `BEHIND_PROXY` (trusts `X-Forwarded-Proto`/`Host`); `LOGGING` to stdout (`LOG_LEVEL`).
- `core/health.py` + `battery_manegement/urls.py`: public `GET /health/` (liveness) and `GET /health/ready/` (database + cache, 503 when either is down) for the load balancer.
- `gunicorn.conf.py` (new): gthread workers, 120 s timeout (AI image generation is synchronous), worker recycling. `Dockerfile`: gunicorn `CMD` + `HEALTHCHECK`. `requirements.txt` (UTF-16, encoding kept): `gunicorn==23.0.0`.
- `deploy/nginx.conf`, `deploy/proxy_params.conf`, `docker-compose.scale.yml` (new reference stack): nginx least-connections load balancer, N web replicas, one-shot `release` (migrate + collectstatic), a single `scheduler` (expire_unpaid_checkouts + expire_products), Redis, MySQL; nginx rate limits on login/OTP.
- `order/services/shiprocket.py` (8 calls) and `company/utils.py` (1 call): added request timeouts (30 s) — a hung upstream can no longer hold a worker forever.
- `core/tests.py` (+6 tests), `.env.example`, `PROJECT_MAIN.md` (new section 2b), `AUDIT.md` (H4 partly addressed), `FRONTEND_UPDATES.md` (rule 3: retry/timeouts/429/503 guidance; A1 rewritten for the real app layout — Flutter web admin panel with Admin/Support/Marketing-partner logins, company web panel — plus CORS guidance and the open Support-role question), this file.

Behaviour impact: none for API responses. Production now keeps MySQL connections for 60 s and Redis calls time out after 2 s instead of hanging. New public URLs `/health/`, `/health/ready/`.
Migrations: none.
Env vars (all optional): `BEHIND_PROXY`, `WEB_CONCURRENCY`, `GUNICORN_THREADS`, `GUNICORN_TIMEOUT`, `GUNICORN_KEEPALIVE`, `GUNICORN_MAX_REQUESTS`, `DB_CONN_MAX_AGE`, `DB_CONNECT_TIMEOUT`, `REDIS_MAX_CONNECTIONS`, `REDIS_CONNECT_TIMEOUT`, `REDIS_SOCKET_TIMEOUT`, `REDIS_IGNORE_EXCEPTIONS`, `LOG_LEVEL`.

Verification: `python manage.py test core product accounts admin_profile AI enquiry agreement commission shiprocket payment order state olx real_estate company` — 126 tests OK on SQLite; `manage.py check` clean; no migration drift; `gunicorn.conf.py` loads (8 workers x 4 threads on this PC).
**Not verified:** gunicorn itself (does not run on Windows), the Docker image build (the image installs only MySQL libraries; `pycairo`/`weasyprint` may need cairo/pango packages — check in staging), nginx config syntax, the compose stack, real MySQL/Redis, and any load test. Capacity numbers are sizing guesses until a load test is run.

Not done (needs approval, priority order): queue for slow work (AI image generation, WhatsApp/email, Shiprocket), pagination of ~27 unpaginated list endpoints + DB indexes, MySQL read replica, S3/CDN for media and static, error tracking and metrics, load test.
