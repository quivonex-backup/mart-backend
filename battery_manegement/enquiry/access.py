from admin_profile.permissions import is_platform_admin


def can_access_partner(user, partner):
    """A marketing partner's own data: the partner themselves or an admin."""
    if is_platform_admin(user):
        return True
    return partner.user_id is not None and partner.user_id == user.id
