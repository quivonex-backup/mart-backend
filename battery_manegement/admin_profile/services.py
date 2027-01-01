"""Link each ``UserAdmin`` to the ``accounts.User`` it acts as in the API.

JWT tokens are resolved against ``AUTH_USER_MODEL`` (``accounts.User``), so an
admin token must be issued for an ``accounts.User``. Admin login keeps using
the ``UserAdmin`` table for the password; this module finds or creates the
matching account. Role ``Admin`` gets ``is_staff`` so the project's existing
admin checks pass; any other admin role gets a normal, non-staff account.
"""

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction


class AdminAccountConflict(Exception):
    """An unrelated customer account already uses this admin's email."""


def _is_admin_role(role):
    return bool(role and str(role.role_name).lower() == "admin")


def _unique_username(base):
    User = get_user_model()
    candidate, n = base[:140], 1
    while User.objects.filter(username__iexact=candidate).exists():
        n += 1
        candidate = f"{base[:130]}_{n}"
    return candidate


def get_or_create_account(admin):
    """Returns the ``accounts.User`` for a ``UserAdmin`` (created on first use)."""
    User = get_user_model()
    want_staff = _is_admin_role(admin.role)

    with transaction.atomic():
        account = admin.account
        if account is None:
            existing = User.objects.filter(email__iexact=admin.email).first()
            if existing is not None:
                already_admin = (
                    existing.is_staff or existing.is_superuser
                    or _is_admin_role(getattr(existing, "role", None))
                )
                if not already_admin:
                    raise AdminAccountConflict(
                        "A customer account already uses this admin's email."
                    )
                account = existing
            else:
                try:
                    with transaction.atomic():
                        account = User(
                            username=_unique_username(f"admin_{admin.username}"),
                            email=admin.email,
                            name=admin.name,
                            phone_number=admin.phone_number,
                            is_active=True,
                        )
                        account.set_unusable_password()
                        account.save()
                except IntegrityError:
                    raise AdminAccountConflict(
                        "Could not create an account for this admin (email or username in use)."
                    )
            admin.account = account
            admin.save(update_fields=["account"])

        changed = []
        if account.role_id != admin.role_id:
            account.role = admin.role
            changed.append("role")
        staff_now = want_staff or account.is_superuser
        if account.is_staff != staff_now:
            account.is_staff = staff_now
            changed.append("is_staff")
        if not account.is_active:
            account.is_active = True
            changed.append("is_active")
        if changed:
            account.save(update_fields=changed)
        return account
