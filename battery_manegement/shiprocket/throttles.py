from rest_framework.throttling import UserRateThrottle


class ShippingRateThrottle(UserRateThrottle):
    """Each shipping preview calls Shiprocket, so limit it per user."""

    scope = "shipping_rates"
    rate = "30/min"
