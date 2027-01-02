# CHANGES.md — current iteration only

## Iteration: 41 — Secure approvals and agreement actions (2027-01-02)

Goal: AUDIT C1 — anyone could approve or reject enquiries and partner applications, and create, approve, reject or terminate company and partner agreements (which drive company activation and commissions).

Files changed:
- `enquiry/views.py`: admin only (JWT + `IsPlatformAdmin`): `EnquiryApproveRejectAPIView` (`enquiry/enquiry/approve-reject/`), `RejectMarketingPartnerAPIView` (`partner/reject/`), `SendToCompanyAPIView` (`enquiry/send-to-company/`).
- `agreement/views.py`: admin only: `CompanyAgreementCreateAPIView`, `CompanyAgreementStatusAPIView` (approve/reject), `CompanyAgreementTerminateAPIView`, `MarketingPartnerAgreementCreateAPIView`, `MarketingPartnerAgreementStatusAPIView`, `MarketingPartnerAgreementTerminateAPIView`. The company and partner *sign* endpoints were already login-protected and are unchanged.
- `enquiry/tests.py` (1 test: all nine reject anonymous and non-admin, admin passes the gate), `PUBLIC_ENDPOINTS.md` regenerated (187 -> 178 public), `AUDIT.md` (C1 update and new item **C4**), `FRONTEND_UPDATES.md`, this file. Logic and responses unchanged.

Behaviour impact: the nine URLs need an admin token (anonymous 401, others 403). Left public on purpose: the enquiry/partner/product-enquiry create endpoints and `partner/complete-registration/` (public sign-up flow).
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI enquiry agreement commission shiprocket payment order state` — 111 tests OK on SQLite; `manage.py check` clean.

Found, not fixed: AUDIT C4 (partner sign-up accepts any role, including Admin).
Still open (PUBLIC_ENDPOINTS.md): master-data create/update/delete in `state/*` and `olx/*`, FCM test, `AI/admin/*`, PropertyUpdate/Approve.
