"""Shared package estimation for Shiprocket quotes and order payloads."""


def _number(value):
    if value is None or str(value).strip() == "":
        return 0.0
    try:
        return float(str(value).strip().split()[0])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError(f"Invalid package measurement: {value}") from exc


def calculate_package_dimensions(product_quantities):
    """Estimate one stackable parcel from (product, quantity) pairs.

    Weight adds for every unit. The parcel footprint uses the largest product
    length and width, and units are stacked vertically by adding their heights.
    This avoids multiplying all three dimensions by quantity.
    """
    total_weight = 0.0
    package_length = 0.0
    package_breadth = 0.0
    package_height = 0.0

    for product, quantity in product_quantities:
        quantity = int(quantity)
        if quantity < 1:
            raise ValueError("Package quantity must be a positive integer.")

        weight = _number(product.weight)
        length = _number(product.length)
        breadth = _number(product.width)
        height = _number(product.height)

        total_weight += weight * quantity
        package_length = max(package_length, length)
        package_breadth = max(package_breadth, breadth)
        package_height += height * quantity

    return {
        "weight": total_weight,
        "length": package_length,
        "breadth": package_breadth,
        "height": package_height,
    }
