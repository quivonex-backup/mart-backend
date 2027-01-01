import hashlib
import requests
import re

from django.conf import settings


SHIPROCKET_BASE_URL = (
    "https://apiv2.shiprocket.in/v1/external"
)


def get_shiprocket_token():

    url = f"{SHIPROCKET_BASE_URL}/auth/login"

    payload = {
        "email": settings.SHIPROCKET_EMAIL,
        "password": settings.SHIPROCKET_PASSWORD,
    }

    response = requests.post(
        url,
        json=payload,
        timeout=30,
    )

    if response.status_code != 200:
        raise Exception(
            f"Shiprocket login failed: "
            f"{response.status_code} - {response.text}"
        )

    data = response.json()

    token = data.get("token")

    if not token:
        raise Exception(
            f"Shiprocket token not received: {data}"
        )

    return token


def generate_pickup_location_name(company):

    name = company.name.strip()

    name = re.sub(
        r"[^A-Za-z0-9]",
        "",
        name
    )

    name = f"{name}{company.id}"

    return name[:36]


def split_shiprocket_address(address):
    """Keep Shiprocket's primary address within 80 chars without losing detail."""
    address = " ".join(str(address or "").split())
    if len(address) <= 80:
        return address, ""

    split_at = address.rfind(" ", 0, 81)
    if split_at <= 0:
        split_at = 80
    return address[:split_at].strip(), address[split_at:].strip()


def generate_versioned_pickup_location_name(company):
    """Build a stable nickname for a distinct set of pickup details."""
    values = [
        company.name or "",
        company.owner_name or "",
        company.email or "",
        company.phone_number or "",
        company.address or "",
        company.village or "",
        company.taluka or "",
        company.district or "",
        company.state or "",
        company.pincode or "",
        str(company.latitude or ""),
        str(company.longitude or ""),
    ]
    suffix = hashlib.sha256("|".join(values).casefold().encode("utf-8")).hexdigest()[:8].upper()
    base = generate_pickup_location_name(company)
    return f"{base[:27]}-{suffix}"


def create_company_pickup_location(company):

    token = get_shiprocket_token()

    # Reuse the company's current nickname when its saved details still match.
    # When they changed, a deterministic replacement nickname lets the seller
    # update the address through QNX without creating duplicates on retries.
    pickup_location = company.pickup_location or generate_pickup_location_name(company)
    address, address_overflow = split_shiprocket_address(company.address)

    if len(address) < 10:
        raise Exception(
            "Company pickup address is invalid. "
            "Address must contain a proper house/flat/road address."
        )

    if company.latitude is None or company.longitude is None:
        raise Exception(
            "Pickup latitude and longitude are required. Select the exact pickup point "
            "on the map and save its coordinates before registering it with Shiprocket."
        )

    latitude = float(company.latitude)
    longitude = float(company.longitude)
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise Exception("Pickup latitude or longitude is outside the valid coordinate range.")

    address_2_parts = [
        address_overflow,
        company.village,
        company.taluka,
        company.district,
    ]
    address_2 = ", ".join(
        str(value).strip() for value in address_2_parts if value
    )
    city = company.district or company.taluka or company.village or ""

    # ==================================================
    # CHECK EXISTING PICKUP LOCATION
    # ==================================================

    existing_url = (
        f"{SHIPROCKET_BASE_URL}"
        "/settings/company/pickup"
    )

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }

    existing_response = requests.get(
        existing_url,
        headers=headers,
        timeout=30,
    )

    if existing_response.status_code != 200:
        raise Exception(
            "Failed to fetch Shiprocket pickup locations: "
            f"{existing_response.status_code} - "
            f"{existing_response.text}"
        )

    existing_data = existing_response.json()

    # Shiprocket response structure can contain data in different
    # fields depending on API response.
    pickup_locations = (
        existing_data
        .get("data", {})
        .get("shipping_address", [])
    )
    if not pickup_locations and isinstance(existing_data.get("data"), list):
        pickup_locations = existing_data["data"]

    # ==================================================
    # DUPLICATE CHECK
    # ==================================================

    def mismatched_fields(location):
        requested_fields = {
            "address": address,
            "address_2": address_2,
            "city": city,
            "state": company.state or "",
            "pin_code": company.pincode or "",
            "email": company.email or "",
            "phone": company.phone_number or "",
            "name": company.owner_name or company.name,
        }
        fields = [
            key for key, value in requested_fields.items()
            if location.get(key) not in (None, "")
            and " ".join(str(location.get(key)).split()).casefold()
            != " ".join(str(value or "").split()).casefold()
        ]
        for key, value in (("lat", latitude), ("long", longitude)):
            stored = location.get(key)
            if stored not in (None, ""):
                try:
                    if abs(float(stored) - value) > 0.00001:
                        fields.append("latitude" if key == "lat" else "longitude")
                except (TypeError, ValueError):
                    fields.append("latitude" if key == "lat" else "longitude")
        return fields

    def find_location(code):
        for item in pickup_locations:
            item_code = item.get("pickup_code") or item.get("pickup_location") or item.get("name")
            if item_code == code:
                return item
        return None

    existing_location = find_location(pickup_location)
    if existing_location:
        mismatch_fields = mismatched_fields(existing_location)
        if not mismatch_fields:
            return {
                "success": True,
                "already_exists": True,
                "pickup_location": pickup_location,
                "pickup_id": existing_location.get("id"),
                "phone_verified": existing_location.get("phone_verified"),
                "response": existing_location,
            }

        replacement_name = generate_versioned_pickup_location_name(company)
        replacement_location = find_location(replacement_name)
        if replacement_location:
            replacement_mismatches = mismatched_fields(replacement_location)
            if replacement_mismatches:
                raise Exception(
                    f"Shiprocket pickup '{replacement_name}' still differs in: "
                    f"{', '.join(replacement_mismatches)}."
                )
            return {
                "success": True,
                "already_exists": True,
                "pickup_location": replacement_name,
                "pickup_id": replacement_location.get("id"),
                "phone_verified": replacement_location.get("phone_verified"),
                "response": replacement_location,
            }
        pickup_location = replacement_name

    # ==================================================
    # PAYLOAD
    # ==================================================

    payload = {
        "pickup_location": pickup_location,
        "email": company.email,
        "phone": company.phone_number,
        "name": (
            company.owner_name
            or company.name
        ),
        "address": address,
        "address_2": address_2,
        "city": city,
        "state": company.state or "",
        "country": "India",
        "pin_code": company.pincode,
        "lat": latitude,
        "long": longitude,
    }

    # ==================================================
    # CREATE PICKUP LOCATION
    # ==================================================

    url = (
        f"{SHIPROCKET_BASE_URL}"
        "/settings/company/addpickup"
    )

    response = requests.post(
        url,
        json=payload,
        headers=headers,
        timeout=30,
    )

    if response.status_code not in [200, 201]:

        raise Exception(
            "Shiprocket pickup location creation failed: "
            f"{response.status_code} - "
            f"{response.text}"
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise Exception(
            "Shiprocket returned a non-JSON response while registering the pickup address."
        ) from exc

    if (
        data.get("success") is False
        or data.get("status") is False
        or data.get("errors")
    ):
        raise Exception(f"Shiprocket rejected the pickup address: {data}")

    return {
        "success": True,
        "already_exists": False,
        "pickup_location": pickup_location,
        "phone_verified": data.get("phone_verified"),
        "response": data,
    }    
    
def get_shiprocket_pickup_locations():
    """
    Fetch all pickup locations registered in the Shiprocket account.
    """
    token = get_shiprocket_token()

    url = f"{SHIPROCKET_BASE_URL}/settings/company/pickup"

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=30,
    )

    if response.status_code != 200:
        raise Exception(
            "Failed to fetch Shiprocket pickup locations: "
            f"{response.status_code} - {response.text}"
        )

    return response.json()
