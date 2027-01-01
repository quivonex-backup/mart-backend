# Frontend handoff: multi-company checkout

Backend flow for frontend integration. Base URL is the configured API host. Send the logged-in user's JWT on every request:

```http
Authorization: Bearer <access_token>
Content-Type: application/json
```

## Prepaid checkout and admin confirmation

### 1. Create the checkout and get totals

```http
POST /shipping/multi-company-checkout/
```

```json
{
  "address_id": 16,
  "payment_method": "PREPAID",
  "items": [
    { "product_id": 73, "quantity": 1 },
    { "product_id": 61, "quantity": 1 }
  ]
}
```

The backend groups items by seller/company, quotes shipping separately from each pickup location, creates one child order per company, and returns the grand total. Use the returned `data.total_amount` as the displayed checkout total. Keep `checkout_id` for payment and later order lookup. Show the company breakdown from `data.orders` (company, items, subtotal, shipping charge, total).

Relevant response shape:

```json
{
  "success": true,
  "data": {
    "checkout_id": 2,
    "checkout_number": "QNXC...",
    "payment_method": "PREPAID",
    "subtotal": "864.88",
    "shipping_charge": "1989.44",
    "total_amount": "2854.32",
    "payment_status": false,
    "orders": [
      {
        "order_id": 70,
        "order_number": "QNX...",
        "company": "Seller name",
        "pickup_location": "SELLER_PICKUP",
        "subtotal": "558.88",
        "shipping_charge": "134.72",
        "total_amount": "693.60",
        "items": [{ "product_id": 61, "name": "Product", "quantity": 1 }]
      }
    ]
  }
}
```

If checkout creation returns an error such as address not found, inactive product, incomplete pickup details, or no available courier, show the backend message and do not continue to payment.

### 2. Request the Razorpay order

```http
POST /payment/razorpay/create-order/
```

```json
{ "checkout_id": 2 }
```

This creates the Razorpay payment order without creating a Shiprocket order or assigning an AWB. On success, use these response fields to open Razorpay Checkout:

- `data.key_id`
- `data.razorpay_order_id` as Razorpay `order_id`
- `data.amount` in paise (not `amount_rupees`)
- `data.currency` (`INR`)
- `data.checkout_id`

Do not open the Razorpay widget until this API returns success. Do not calculate the payable amount from product prices in the frontend; use the backend `amount`.

### 3. Complete Razorpay and verify with the backend

Open Razorpay Checkout with the successful create-order response. In the Razorpay success callback, post the returned values to the backend:

```http
POST /payment/razorpay/verify-payment/
```

```json
{
  "checkout_id": 2,
  "razorpay_order_id": "order_...",
  "razorpay_payment_id": "pay_...",
  "razorpay_signature": "..."
}
```

Only treat payment as verified after this API responds. Do not mark the order paid based only on the browser callback. The backend validates the signature and fetches the captured payment from Razorpay.

The response includes `payment_status` and `shipping`. For multi-company checkout, `shipping` reports that each child order is awaiting admin confirmation. Show the order as paid and awaiting confirmation; do not ask the buyer to pay again. The admin then uses the existing admin order list and Shiprocket creation/AWB actions. Those actions require admin/staff authentication.

### 4. Refresh checkout/order status

```http
POST /shipping/checkout-detail/
```

```json
{ "checkout_id": 2 }
```

Use this endpoint after verification or when reopening the order screen. It returns checkout payment status, each company child order, `admin_confirmed` and `admin_confirmed_at`, its items/totals, and shipment/AWB/tracking details when available. Poll or refresh this endpoint to update the buyer-facing admin review state.

## COD checkout

Create checkout with `"payment_method": "COD"`. The backend creates local child orders only; it does not call Shiprocket during checkout. There is no Razorpay step for COD. Show the order as awaiting admin confirmation and do not show a shipment or AWB until the admin processes the order.

## UI requirements

- Render subtotal, shipping and total from backend decimal strings; format as INR without recomputing.
- Show each seller as a separate shipment/order group because pickup locations and AWBs are separate.
- Disable duplicate payment submission while the create-order or verify request is pending.
- On Razorpay dismissal/failure, keep the checkout unpaid and allow the buyer to retry through create-order.
- Keep `checkout_id`, not only the first `order_id`, as the payment and order-detail identifier.
- After prepaid verification, show a clear “Paid — awaiting admin confirmation” state until order detail reports confirmation/shipment progress.
- Handle `400`, `404`, `409`, and `502` using the backend `message`; retain the response's per-company detail when present.

## API references

- `POST /shipping/multi-company-checkout/`
- `POST /payment/razorpay/create-order/`
- `POST /payment/razorpay/verify-payment/`
- `POST /shipping/checkout-detail/`
