# CHANGES.md — current iteration only

## Iteration: 35 — Admin-only product moderation and payment prices (2027-01-01)

Goal: AUDIT C1 — these endpoints were public: anyone could approve or reject any product (approving also emails the company and activates the product) and change the prices companies/buyers pay.

Files changed:
- `product/views.py` — `ApproveProductAPIView` (`product/approve/`), `RejectProductAPIView`, `ApproveProductUpdateAPIView`, `RejectProductUpdateAPIView` now use `JWTAuthentication` + `IsPlatformAdmin`.
- `payment/views.py` — `CreatePaymentSettingAPIView` (`payment/payment-setting/create/`) and `UpdateCompanyRegistrationAmountAPIView` (`payment/payment-setting/company-registration/update/`) likewise.
- `product/tests.py`, `payment/tests.py` — 3 tests (anonymous/non-admin rejected and nothing changes, including all four moderation views and both price views; admin can approve/passes the gate).
- `AUDIT.md`, `FRONTEND_UPDATES.md`, this file.

Behaviour impact: the six endpoints need `Authorization: Bearer <admin token>` (anonymous 401, non-admin 403). Logic and responses are unchanged. Any company or public screen that called them directly will now fail; approval and price screens belong to the admin panel (log in again after iteration 33).
Migrations: none. Env vars: none.

Verification: `python manage.py test product accounts admin_profile AI commission shiprocket payment order state` — 95 tests OK on SQLite; `manage.py check` clean, no migration drift.

Remaining C1 (~220 public views): e.g. role CRUD (`admin_profile.CreateRoleView`/`UpdateRoleView`/`SoftDeleteRoleView`), `state/*` create/update/delete, `agreement.*TerminateAPIView`, `olx` plan/category/settings, `AI.AIAdmin*`, `real_estate.PropertyApproveAPIView`, FCM test, `PropertyUpdateAPIView`. `DeleteApprovedProductAPIView` was not touched (a company may use it).
