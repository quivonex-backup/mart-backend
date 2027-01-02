# CHANGES.md — current iteration only

## Iteration: 37 — Frontend handoff refresh (2027-01-02), plus iteration 36 (public endpoint scan) not yet committed

Goal: give the React and Flutter developers one complete, ordered list of every API-facing change since the first handoff.

Files changed:
- **Removed:** `FRONTEND_HANDOFF.md`, `FRONTEND_CHANGES_REACT.md`, `FRONTEND_CHANGES_FLUTTER_ADMIN.md` (their base checkout/admin flow now lives in `FRONTEND_UPDATES.md` section 6, with the outdated "no refunds / awaiting admin only" statements corrected), the duplicate `battery_manegement/CLAUDE.md` (the repo-root `CLAUDE.md` is the one kept) and `AI/Documents/README.md` (its key facts moved to `PROJECT_MAIN.md`, AI section item 9). All are still in git history. Kept markdown: `PROJECT_MAIN.md`, `CHANGES.md`, `AUDIT.md`, `FRONTEND_UPDATES.md`, `PUBLIC_ENDPOINTS.md`, root `CLAUDE.md`.
- `FRONTEND_UPDATES.md` — reorganised: "read this first" box (admins re-login, many endpoints now need a token, more lockdowns coming), breaking-changes table extended with the admin login/create, user lists, product moderation, payment prices, AI cleanup and commission webhook changes; admin items split into 3.5 (login/create), 3.6 (lists), 3.7 (moderation/prices/cleanup); test checklist extended (admin re-login, refund, expired checkout).
- `CHANGES.md` — this file.

Behaviour impact: documentation only. Migrations: none. Env vars: none.

Also in the same uncommitted batch (iteration 36): `core/management/commands/list_public_endpoints.py`, `PUBLIC_ENDPOINTS.md` (230 of 434 API endpoints are public, grouped for a decision), `core/tests.py` (1 test), `AUDIT.md` C1 pointer, `PROJECT_MAIN.md`. Read-only scan; no endpoint behaviour changed. `manage.py test core product accounts admin_profile AI commission shiprocket payment order state` — 96 tests OK on SQLite.

Next (needs owner decision): lock down the open Shiprocket operations (`manual-delivered`, label, manifest, pickup, cancel-pickup, return shipment, `prepaid-cancelled-orders`), bank-details and partner wallet endpoints, then the master-data and AI admin views listed in `PUBLIC_ENDPOINTS.md`.
