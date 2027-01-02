# CHANGES.md — current iteration only

## Iteration: 43 — Secure master-data changes (2027-01-02)

Goal: AUDIT C1 — anyone could create, rename or delete states, districts, talukas, villages and the OLX marketplace plans, pricing, categories, attributes and settings.

Files changed:
- `state/views.py`: admin only (JWT + `IsPlatformAdmin`): State, District and Taluka create/update/delete, Village create/delete. The read endpoints (`get_state`, `get_districts`, `get_talukas`, `get_villages`, `*_retrieve`, `*_retrieveAll*`) stay public because registration and address forms need them.
- `olx/views.py`: admin only: attribute, category, subcategory create; subcategory delete; plan create; pricing create; settings create/update; communication-plan create/update; communication-settings update. Reads (lists of plans, pricing, categories, settings, communication settings, listings) stay public. `olx/enquiries/` (the caller's own enquiries) now needs a login — it already filtered by `request.user`, so anonymous calls failed with a server error.
- `state/tests.py`, `olx/tests.py` (4 tests in total: every write view rejects anonymous/normal user and lets an admin through; dropdown reads stay public; own-enquiries needs login).
- `PUBLIC_ENDPOINTS.md` regenerated (178 -> 155 public), `AUDIT.md`, `FRONTEND_UPDATES.md`, this file. Logic and responses unchanged.

Behaviour impact: these create/update/delete URLs need an admin token (anonymous 401, others 403). Any non-admin screen that edits master data will now fail.
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI enquiry agreement commission shiprocket payment order state olx` — 118 tests OK on SQLite; `manage.py check` clean.

Still open (PUBLIC_ENDPOINTS.md): FCM test, `AI/admin/*` dashboards, real_estate PropertyUpdate/Approve, remaining list endpoints (listed in the file).
