# CHANGES.md — current iteration only

## Iteration: 39 — Secure bank details and partner wallet (2027-01-02)

Goal: AUDIT C1 — a marketing partner's bank account/UPI details and wallet/commission figures could be read by anyone, and anyone could create or overwrite bank details (a payout-redirect risk).

Files changed:
- `enquiry/access.py` (new): `can_access_partner(user, partner)` — true for an admin, or the login user linked to that `MarketingPartner` (`partner.user`).
- `admin_profile/permissions.py`: added `is_platform_admin(user)` (same rule as before); `IsPlatformAdmin` now uses it.
- `enquiry/views.py`: `CreateBankDetailsAPIView`, `UpdateBankDetailsAPIView`, `RetrieveBankDetailsAPIView` now need a JWT login and return 403 (`You are not allowed to access these bank details.`) unless the caller is that partner or an admin. The update also ignores a `marketing_partner` value in the body, so bank details can no longer be moved to another partner.
- `commission/views.py`: `MarketingPartnerWalletDetailsAPIView` (`marketing-partner/wallet/`) and `MarketingPartnerOrderCommissionAPIView` (`marketing-partner/order-commission/`) need a JWT login and 403 for anyone but that partner or an admin. **Bug fixed on the way:** the wallet view used `Sum` and `Q` without importing them, so it crashed (500) whenever a wallet existed; added `from django.db.models import Q, Sum`.
- `enquiry/tests.py`: 5 tests (anonymous/stranger/owner/admin for each endpoint; update cannot re-assign the partner; create only for your own partner).
- `PUBLIC_ENDPOINTS.md` regenerated (217 -> 212 public), `AUDIT.md`, `FRONTEND_UPDATES.md`, this file.

Behaviour impact: the five URLs need `Authorization: Bearer <token>` of the partner's own login (or an admin). Requests for another partner's id get 403. A partner with no linked login (`MarketingPartner.user` empty) can only be served by an admin until one is linked. Responses are otherwise unchanged; the wallet endpoint now actually returns data.
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI enquiry commission shiprocket payment order state` — 106 tests OK on SQLite; `manage.py check` clean.

Still open (PUBLIC_ENDPOINTS.md): enquiry lists and counts, agreement list/download, master-data create/update/delete in `state/*` and `olx/*`, FCM test, `AI/admin/*`, PropertyUpdate/Approve.
