# CHANGES.md — current iteration only

## Iteration: 45 — Review of the remaining public endpoints (2027-01-02)

Goal: read the 134 endpoints still public after iteration 44 and sort them into fix-next, data-exposure and fine-as-is.

Files changed: `AUDIT.md` (new section "Review of the remaining 134 public endpoints") and `FRONTEND_UPDATES.md` (new section A: a to-do list per app — Flutter admin panel, Flutter company panel, Flutter e-commerce app, React website, marketing-partner screens — plus the "coming next" warning; old sections relabelled). No code, migrations or env vars changed.

Findings (details in AUDIT.md): unauthenticated writes on products, companies, suppliers, roles and plans; public bulk email (`businessman/send-email`); public product creation; company endpoints exposing every company field (GST, PAN, email, phone); OTP endpoints with no rate limit or attempt limit. Several scan hits were false positives (webhooks with tokens, views that check auth inside).

Verification: read-only review of the view code; nothing executed or changed.
