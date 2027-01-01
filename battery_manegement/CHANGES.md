# CHANGES.md — current iteration only

## Iteration: 26 — Frontend handoff for iterations 13-25 (2027-01-01)

Goal: give the React and Flutter developers one document of every API-facing change made since the last handoff.

Files changed:
- `FRONTEND_UPDATES.md` (new) — breaking changes table, React buyer notes (stock 409, cancel-order, webhook-recorded payments), Flutter admin notes (idempotent create-order/assign-awb, stricter AWB fallback with `fallback_attempts`), unchanged endpoints, test checklist.
- `CHANGES.md` — this file.

Behaviour impact: documentation only. No code, migrations or env vars changed.
Verification: shapes checked against the current views (cancel-order success response, 409 body from `shiprocket/views.py`, assign-awb `already_assigned`, fallback `skipped` reasons).
Not verified: responses were not exercised against a live server.
