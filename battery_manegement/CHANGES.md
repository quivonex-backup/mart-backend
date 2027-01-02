# CHANGES.md — current iteration only

## Iteration: 42 — Block admin role on public sign-up (AUDIT C4) (2027-01-02)

Goal: anyone with a verified email code could create an admin account by choosing the Admin role in a public sign-up.

Files changed:
- `admin_profile/permissions.py`: added `is_admin_role(role)` (role name `Admin`, case-insensitive).
- `enquiry/views.py` (`CompleteMarketingPartnerRegistrationAPIView`, `enquiry/partner/complete-registration/`): returns 400 `This role cannot be assigned through registration.` when the requested role is Admin.
- `accounts/serializers.py` (`UserRegisterSerializer`, used by the public `accounts/register/`): `role` field validation rejects the Admin role with the same message.
- `accounts/tests.py`: 3 tests (serializer rejects Admin, still accepts another role; partner registration rejects Admin, creates no user, and still works with another role).
- `AUDIT.md` (C4 marked fixed, with a follow-up), this file.

Behaviour impact: only the Admin role is refused on these two public endpoints; all other roles are accepted exactly as before, and no role-less behaviour changed. Admins are created through the admin-only `admin/create/`.
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI enquiry agreement commission shiprocket payment order state` — 114 tests OK on SQLite; `manage.py check` clean; no migration drift.

Not verified: against MySQL. **Action for the owner:** review existing users with the Admin role for accounts created through these endpoints before this fix.
