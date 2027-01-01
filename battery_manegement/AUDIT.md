# AUDIT.md — Code audit (reviewed 2026-12-19)

## Latest verification (2026-12-19)

- Git working tree is clean; `git diff --check` and a source/doc merge-marker scan found no unresolved textual conflicts.
- Python compilation and `manage.py check` pass.
- `manage.py makemigrations --check --dry-run` reports no model changes, but could not check migration history because MySQL on localhost was unreachable. Database-backed tests and migrations were not run.
- The critical webhook, image cleanup, property update, and user-list permission findings below were rechecked in source. Payment and end-to-end business flows still need runtime review.
- Existing `.gitignore` already excludes the Firebase service-account JSON and local `.env`; C4 below is narrowed to the repository-root gap and credential hygiene.

Scope: static review of structure, settings, auth/permissions, payments/webhooks, grep-based pattern scans across all 22 apps. **No code was changed.** Not every 57k lines was read line-by-line; items marked *(verified)* were read in source, *(scan)* come from grep/AST counts and should be spot-checked before fixing.
Fix status legend: `[ ]` open · `[x]` fixed (see CHANGES.md) · `[~]` needs owner decision (behaviour change).

## CRITICAL

- [~] **C1. Most endpoints are public — no default permission.** *(verified + scan)* `REST_FRAMEWORK` has no `DEFAULT_PERMISSION_CLASSES`, so DRF defaults to `AllowAny`. Scan: **~229 of ~439** APIView classes declare no `permission_classes`. Verified examples reachable by anyone: `product.ApproveProductAPIView` (approve any product), `admin_profile.CreateRoleView`/`UpdateRoleView`/`SoftDeleteRoleView`, `payment.CreatePaymentSettingAPIView` & `UpdateCompanyRegistrationAmountAPIView` (change prices), `accounts.UserListView` (**dumps all users**) / `UserCountView`, all `state/*` create/update/delete, `agreement.*TerminateAPIView`, `olx` plan/category/settings create/update, `AI.AIAdmin*` views, `real_estate.PropertyApproveAPIView`. Per-app counts: state 27/27, enquiry 32/49, product 33/67, olx 23/43, real_estate 22/28, admin_profile 16/23, company 14/23, shiprocket 13/43, accounts 11/19, AI 11/24.
  *Fix approach (needs sign-off):* introduce a small `IsAdminRole`/`HasRole(...)` permission, apply per view, starting with write/admin endpoints; keep public read endpoints public deliberately. Do it app-by-app with the front-end team since clients may call these without a token today.
- [~] **C2. Unauthenticated destructive/ops endpoints.** *(verified)* `AI.AIImageGenerationCleanupExecuteAPIView` (`AllowAny`, `authentication_classes=[]`) — deletes S3 images/records for anyone who can POST; its Preview twin leaks keys/URLs. `accounts.TestFCMNotificationAPIView` (`AllowAny`) lets anyone push a notification to any `user_id`. `real_estate.PropertyUpdateAPIView` is `AllowAny` and updates any property by id. `commission.ShiprocketDeliveryWebhookAPIView` is `AllowAny` with **no token check** (code comment says to replace) and **credits wallets** for any posted `order_number` whose order is DELIVERED. It is idempotent (row lock + existing-credit checks *(verified)*), so the risk is unauthorised triggering/timing, not double-credit. (The other webhook `shiprocket.ShiprocketWebhookAPIView` correctly uses `compare_digest` on `x-api-key`; reuse that.)
- [~] **C3. Admin JWTs are issued for a different table than the one JWTAuthentication reads.** *(verified)* `admin_profile.UserAdmin` is a plain model, but login uses `RefreshToken.for_user(user)`; `JWTAuthentication` resolves `user_id` against `AUTH_USER_MODEL` (`accounts.User`). An admin token with id N therefore authenticates as `accounts.User` with id N (privilege confusion / broken admin auth). Needs a decision: unify admin into `accounts.User(role=…)` or add a custom authentication class for `UserAdmin`.
- [ ] **C4. Secrets handling.** `battery_manegement/.gitignore` already excludes local `.env` and Firebase service-account JSON, and neither is tracked. The Git root is the parent folder, so its `.venv/` has no root ignore rule; add a root `.gitignore` before adding files at the root. Review whether credentials in local `.env` were shared or reused elsewhere. `docker-compose.yml` contains hard-coded development DB passwords; replace them before deployment.
- [~] **C5. Plaintext password emailed on registration.** *(verified)* `accounts.RegisterUserView` puts the raw password into the welcome email (text + HTML). Remove the password line (low-risk, recommended).

## HIGH

- [ ] **H1. OTP weaknesses.** *(verified)* `random.randint` (not `secrets`); no attempt limit or resend throttle on `verify-otp`/`send-otp`/forgot-password → 6-digit brute-force feasible; email text says "valid 10 minutes" but model expires at 5. `VerifyOTPView` leaks whether an OTP exists. `SendOTPView` allows unlimited email sending (spam/cost).
- [ ] **H2. No rate limiting anywhere except AI chat** (`AI/throttles.py`, 30/min). Login, OTP, enquiry/contact forms, AI endpoints are unthrottled. Add DRF `DEFAULT_THROTTLE_RATES` (anon/user) + scoped throttles on auth.
- [ ] **H3. Login:** no lockout; distinguishes "invalid username" vs "invalid password" in `admin_profile` login (user enumeration); JWT access lifetime default 24 h (`JWT_ACCESS_TOKEN_MINUTES=1440`) with no blacklist/rotation (`rest_framework_simplejwt.token_blacklist` not installed) so logout/delete-account cannot revoke tokens.
- [ ] **H4. Production hardening missing:** no `SECURE_SSL_REDIRECT`, `SECURE_HSTS_*`, `SECURE_PROXY_SSL_HEADER`; only session/CSRF cookie secure flags are set. `STATIC_ROOT` undefined (no collectstatic). `TIME_ZONE="UTC"` (business is India — confirm intended). `runserver` used in compose; no gunicorn/uwsgi config. `AWS_S3_CUSTOM_DOMAIN` hard-coded `s3.amazonaws.com` form.
- [ ] **H5. Payment-flow integrity:** signature verification exists in 6+ places via copy-pasted code. Confirm each verifies **amount and order ownership**, is **idempotent** (replaying `verify` must not double-activate/credit), and handles Razorpay's own webhook (none exists — only client-initiated verify, so a user who pays and closes the app is never reconciled). *(scan, needs per-flow review)*
- [ ] **H6. No tests** (1 test function in the repo) and no CI. Any refactor is unsafe without at least smoke tests for auth, order, payment verify, commission credit.
- [ ] **H7. Model/migration drift suspicion:** `__pycache__` holds migrations that no longer exist (accounts `0014_delete_fcmtoken`, `0013_alter_fcmtoken_token`, admin_profile `0003_rename_user_useradmin` …) while `accounts/models.py` still defines `FCMToken`. Run `python manage.py makemigrations --check --dry-run` against the real DB before any deploy; do not delete migrations.

## MEDIUM

- [ ] **M1. Error handling:** 195 `except Exception`, 6 bare `except:` that swallow errors; **239 `print()`** calls instead of `logging` (may leak data to stdout). Only a few modules use `logger`.
- [ ] **M2. Giant files / duplication:** 6 view files > 2k lines (shiprocket 9.4k). Four separate Shiprocket clients, 8+ copies of `s3_upload.py`, duplicated `AI/llm` vs `AI/Documents/llm`, duplicate class names in one module (later silently overrides earlier: `UserAdminLoginAPIView`, `LatestApprovedProductAPIView`, `CompanyProductEnquiryListAPIView`, state views). Large commented-out legacy code blocks (e.g. old `LoginView`s in accounts, old webhook in shiprocket).
- [ ] **M3. API design:** reads/lists/deletes via `POST`; inconsistent response envelopes/status codes (some errors return HTTP 200 with `serializer.errors`, e.g. `CreateRoleView`); `UserListView` returns every user with no pagination. No pagination class configured. No API versioning/schema/docs.
- [ ] **M4. Performance:** no `select_related/prefetch_related` audit done; `User.objects.all()` unpaginated; AI chat does regex + LLM calls synchronously in-request; image generation is synchronous inside the request (documented, no Celery) → worker timeouts under load. Email sent synchronously inside request handlers (SMTP timeout 30 s).
- [ ] **M5. Data model:** many `CharField` money/status without validators; `Order.company` single-company per order; Company `state/district/...` are free-text not FKs to `state` app; `Company.name`, `gst_number`, `registration_no`, `company_pan_no` unique+nullable (OK on MySQL but verify). PII (Aadhaar/PAN/bank details in `MarketingPartner`/`BankDetails`/agreements) partially encrypted: `FIELD_ENCRYPTION_KEY` is used (Fernet) only in `enquiry/serializers.py`; verify which fields go through it and that Aadhaar/PAN in `agreement` are covered too.
- [ ] **M6. Management command misplacement:** `olx/commands/expire_bazaar_listings.py` is not in a `management/commands/` package → unrunnable via `manage.py`; scheduling for both expiry commands is undocumented.
- [ ] **M7. Dependencies:** `requirements.txt` is **UTF-16 encoded** (pip on Linux/Docker will fail to read it) and is a full `pip freeze` (includes transitive pkgs, Windows-specific ones may break); no pinned dev/prod split. Dockerfile builds fine only if the file is re-encoded to UTF-8. `weasyprint` needs OS libs not installed in the Dockerfile.
- [ ] **M8. Media:** `MEDIA_ROOT` files served via `static()` only when `DEBUG`; `media/enquiry_attachments`, `media/partner` hold user uploads in the repo folder (should not be committed; confirm S3 migration).

## LOW

- `DEFAULT_FROM_EMAIL` built from `EMAIL_HOST_USER` (empty user → malformed sender). `.vscode/settings.json`, `db.sqlite3`, `__pycache__` multiple Python versions (3.10/3.11/3.14) present. Folder/app names misspelt (`battery_manegement`, `Franchicies`) — **do not rename** (migrations/imports depend on them). Mixed Marathi/English comments. `AI/Documents/README.md` documents an older generation of the AI module. Duplicate imports at top of many views.

## Suggested fix order (lowest risk → highest)
1. C4 `.gitignore` additions (no runtime effect) · C5 remove password from email · M7 re-encode `requirements.txt` to UTF-8.
2. C2: token-protect `commission` webhook (reuse Shiprocket token pattern), protect FCM test + AI cleanup + PropertyUpdate.
3. C1/C3 with a role-permission class, rolled out app by app with the client developers.
4. H1/H2 throttling & OTP hardening · H5 payment idempotency review · H6 smoke tests.
5. M-series cleanups (logging, dedupe) only when touching those files.
