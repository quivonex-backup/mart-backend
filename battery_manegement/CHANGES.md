# CHANGES.md — current iteration only

## Iteration: 44 — Secure AI admin, FCM test and real-estate administration (2027-01-02)

Goal: AUDIT C1 — AI analytics/conversations/settings dashboards, AI image plan management, a real push-notification sender and real-estate approvals/creation were all public.

Files changed:
- `AI/views.py`: admin only (JWT + `IsPlatformAdmin`): `AIAdminAnalytics`, `AIAdminConversationList`, `AIAdminConversationDetail`, `AIAdminDashboard`, `AIAdminMessageDetail`, `AIAdminSettings`, `AIAdminUsage`, and image-generation plan create / update / deactivate. (The plan list stays public so the app can show plans.)
- `accounts/views.py`: `TestFCMNotificationAPIView` (`accounts/test-fcm-notification/`) is admin only; it sent a real push to any user id.
- `real_estate/views.py`: admin only: `PropertyApprove`, `AmenityCreate`, `BuilderCreate`, `AssignPropertyEnquiry`, `PropertySubscriptionSettingCreate`, `RealEstateChannelPartnerCreate`, `RealEstatePropertyCommissionCreate`, and the all-enquiries lists `PropertyEnquiryList` and `PropertyEnquiryMultipalFilterList`. `PropertyUpdateAPIView` (`property-update/`) now needs a login and only the property's `agent`, its marketing partner's login or an admin may update it (403 otherwise).
- `real_estate/tests.py` (2 tests), `PUBLIC_ENDPOINTS.md` regenerated (155 -> 134 public), `AUDIT.md`, `FRONTEND_UPDATES.md`, this file. Logic and responses unchanged.

Behaviour impact: these URLs need a token (admin, or the property's agent/partner for property update). Property browse/list/detail, enquiry create, referral-link and `MyEnquiryMarketingPartnerList` endpoints stay public.
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI enquiry agreement commission shiprocket payment order state olx real_estate` — 120 tests OK on SQLite; `manage.py check` clean; no migration drift.

Found, not fixed: `enquiries/filter/` always 500s (see AUDIT). Still open (PUBLIC_ENDPOINTS.md): remaining public lists, browse and login/registration endpoints (most are meant to be public).
