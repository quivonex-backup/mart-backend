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
