from django.conf import settings
from rest_framework.permissions import BasePermission


def is_admin_role(role):
    """True for the privileged ``Admin`` role (must never be self-assigned)."""
    return bool(role and str(getattr(role, "role_name", "")).strip().lower() == "admin")


def is_platform_admin(user):
    """Staff, superuser, or a user whose role is ``Admin``."""
    if not (user and user.is_authenticated):
        return False
    role_name = getattr(getattr(user, "role", None), "role_name", "")
    return bool(
        user.is_staff or user.is_superuser or str(role_name).lower() == "admin"
    )


class IsPlatformAdmin(BasePermission):
    """Logged-in staff, superuser, or a user whose role is ``Admin``."""

    message = "Admin access required."

    def has_permission(self, request, view):
        return is_platform_admin(request.user)


def is_support_user(user):
    """A logged-in user whose role name is listed in ``SUPPORT_ROLE_NAMES``."""
    if not (user and user.is_authenticated):
        return False
    role_name = str(getattr(getattr(user, "role", None), "role_name", "")).strip().lower()
    names = {str(n).strip().lower() for n in getattr(settings, "SUPPORT_ROLE_NAMES", [])}
    return bool(role_name and role_name in names)


class IsAdminOrSupport(BasePermission):
    """Admins, plus the Support role. Use only on read-only list/count views."""

    message = "Admin or support access required."

    def has_permission(self, request, view):
        return is_platform_admin(request.user) or is_support_user(request.user)
