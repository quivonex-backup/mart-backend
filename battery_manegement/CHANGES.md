# CHANGES.md — current iteration only

## Iteration: 40 — Secure enquiry/partner lists, counts and agreements (2027-01-02)

Goal: AUDIT C1 — lists and counts of every enquiry, marketing partner/head and agreement (with names, phones, emails, addresses) were public, and anyone could download any agreement PDF by id.

Files changed:
- `enquiry/access.py`: added `can_access_company(user, company)` (company owner login or admin).
- `enquiry/views.py`:
  - **Admin only** (JWT + `IsPlatformAdmin`, 403 otherwise) — lists of all records: `enquiry_list`, `uenquiry_list`, `latest-enquiries`, `latest-uenquiries`, `enquiry/approved-list`, `company-product-enquiries`, `marketing-partners/list`, `marketing-heads/list`, `approved-marketing-partners/list` and `/count`, `product-enquiry-delivered-list`, `-delivered-all-list`, `product-enquiry/completed-all-list`, `product-enquiry/dispatched-all-list`, and the totals `enquiry-count`, `product-enquiry-complete-count`, `product-enquiry/paid_unpaid_count`.
  - **Login + own data** (403 for others): `company-wise-enquiry_complete-count` and `company-wise-product-enquiry-count` (company owner or admin), `partner-companies` and `referred-partners` (that partner or admin).
- `agreement/views.py`: `company-agreement/list` and `marketing-partner-agreement/list` are admin only (companies/partners already have the `My...` endpoints); `company-agreement/download` and `marketing-partner-agreement/download` need a login and only that agreement's company owner / partner or an admin. The blank `agreement/sample/download` stays public on purpose.
- `enquiry/tests.py`: 4 tests. `PUBLIC_ENDPOINTS.md` regenerated (212 -> 187 public), `AUDIT.md`, `FRONTEND_UPDATES.md`, this file. Logic and response shapes unchanged.

Behaviour impact: the listed URLs need `Authorization: Bearer <token>`. Anything a company or partner app called for "all" data (for example a partner app showing the approved-partner list) now gets 403 and must use its own scoped endpoint or be added as one on request.
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI enquiry agreement commission shiprocket payment order state` — 110 tests OK on SQLite; `manage.py check` clean.

Still open (PUBLIC_ENDPOINTS.md): enquiry/registration create and approve/reject endpoints, agreement create/approve/terminate, master-data create/update/delete in `state/*` and `olx/*`, FCM test, `AI/admin/*`, PropertyUpdate/Approve.
