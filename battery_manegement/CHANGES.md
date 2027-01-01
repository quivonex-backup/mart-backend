# CHANGES.md — current iteration only

## Iteration: 32 — Secure the AI image cleanup endpoints (2027-01-01)

Goal: AUDIT C2 (part) — `image-generation/admin/cleanup/execute/` (deletes S3 images and clears DB keys) and `.../preview/` (lists S3 keys and URLs) were public.

Files changed:
- `AI/permissions.py` (new) — `IsPlatformAdmin`: logged in and staff, superuser, or role `Admin` (same rule used elsewhere in the project).
- `AI/views.py` — `AIImageGenerationCleanupPreviewAPIView` and `AIImageGenerationCleanupExecuteAPIView` now use `JWTAuthentication` + `IsPlatformAdmin` instead of `AllowAny` with no authentication. Cleanup logic unchanged (execute still needs `confirm=true`).
- `AI/tests.py` — 3 tests: anonymous and non-admin rejected (nothing deleted), admin passes the gate.
- `AUDIT.md`, this file.

Behaviour impact: both URLs now need `Authorization: Bearer <admin token>`. Anonymous -> 401, non-admin -> 403. Note: the token must belong to an `accounts.User` (see AUDIT C3: tokens issued for the separate `UserAdmin` table do not authenticate anywhere). If the admin panel that calls cleanup logs in through that table, it will get 401 until C3 is resolved.
Migrations: none. Env vars: none.

Verification: `python manage.py test AI commission shiprocket payment order state` — 80 tests OK on SQLite; `manage.py check` clean.

Remaining in C2 (each needs owner OK): FCM test notification (`accounts.TestFCMNotificationAPIView`), `real_estate.PropertyUpdateAPIView`. Other `AI` admin endpoints (dashboard, settings, conversations) still have `IsAdminUser` commented out — same class of issue, not changed.
