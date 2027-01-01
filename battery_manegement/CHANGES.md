# CHANGES.md — current iteration only

## Iteration: 34 — Secure the user-list endpoints (2027-01-01)

Goal: AUDIT C1/C3 — two endpoints returned every user to anyone: `POST /accounts/users/` (id, username, name, email, phone, active flag, role, companies) and `POST /admin_profile/admins/` (despite its name it lists all `accounts.User` rows: id, username, name, email, phone, role).

Files changed:
- `accounts/views.py` (`UserListView`) and `admin_profile/views.py` (`UserListView`) — now `JWTAuthentication` + `IsPlatformAdmin` (staff, superuser or role `Admin`). Response bodies are unchanged.
- `admin_profile/tests.py` — 2 tests covering both URLs: anonymous -> 401/403 and no data, non-admin -> 403 and no data, admin -> 200 with users.
- `AUDIT.md`, this file.

Behaviour impact: both URLs need `Authorization: Bearer <admin token>`. Anything that called them anonymously (admin panel user table, dropdowns, an app screen) will now get 401/403. Admin tokens work since iteration 33 (admins must log in again). `accounts.UserCountView` (count only) is still public.
Migrations: none. Env vars: none.

Verification: `python manage.py test accounts admin_profile AI commission shiprocket payment order state` — 91 tests OK on SQLite; `manage.py check` clean.

Remaining: FCM test notification and PropertyUpdate (C2), the rest of C1 (about 225 other public views), admin OTP/forgot-password fix, shadowed duplicate login class.
