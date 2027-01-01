# CHANGES.md — current iteration only

## Iteration: 33 — Fix admin authentication (AUDIT C3, option A) (2027-01-01)

Goal: admin tokens were issued for a `UserAdmin` row but resolved against `accounts.User` (same numeric id = wrong person), and anyone could create admins. Owner chose option A: admins act as normal `accounts.User` accounts.

Files changed:
- `admin_profile/models.py` + `migrations/0006_useradmin_account.py` — new nullable `UserAdmin.account` (OneToOne to `accounts.User`). No data migration: links are made on first login.
- `admin_profile/services.py` (new) — `get_or_create_account(admin)`: uses the linked account; otherwise links an existing account with the same email **only if it is already staff/superuser/role Admin**, refuses (409) if it is an ordinary customer account, else creates `admin_<username>` with an unusable password. Syncs `role`; `is_staff` only for role `Admin` (other admin roles get a non-staff account, so they do NOT pass the admin checks).
- `admin_profile/views.py` — `UserAdminLoginAPIView` (the live, later definition) issues the token for the linked account and returns `user.account_user_id` (`user.id` is still the admin id). `UserAdminCreateAPIView` now requires an admin token, creates the linked account in the same transaction and returns 409 (nothing saved) on an email clash.
- `admin_profile/permissions.py` (new) — `IsPlatformAdmin` (moved here; `AI/permissions.py` re-exports it).
- `admin_profile/tests.py` — 9 tests. `PROJECT_MAIN.md`, `AUDIT.md`, `FRONTEND_UPDATES.md`.

Behaviour impact:
- Admin panel / Flutter admin: same login URL and request; the token now authenticates as the admin's own account, so admin-only endpoints work by design instead of by id coincidence. **Tokens issued before the deploy are still mis-resolved until they expire (access 24 h, refresh 7 days): admins must log in again.** To cut them off immediately, rotate `SECRET_KEY` (logs everybody out).
- `admin_profile/admin/create/` now needs `Authorization: Bearer <admin token>`; anonymous -> 401, non-admin -> 403. First admin on a fresh database: create it in `manage.py shell` (see PROJECT_MAIN.md).
- If an admin's email belongs to an ordinary customer account, that admin cannot log in (409) until the developer resolves it.
Migrations: `admin_profile 0006_useradmin_account` — run `python manage.py migrate admin_profile`. Env vars: none.

Verification: `python manage.py test admin_profile AI commission shiprocket payment order state` — 89 tests OK on SQLite; `manage.py check` clean, no migration drift. Not run against MySQL or the real admin app. Before deploying, list `UserAdmin` emails and check each against `accounts.User` emails (clashes will 409).

Not changed (still open): public `admin_profile.UserListView`, admin OTP/forgot-password (looks up `accounts.User` but `OTP.user` is `UserAdmin`; reset never saves), shadowed duplicate `UserAdminLoginAPIView`, other admin-panel endpoints with commented-out permissions.
