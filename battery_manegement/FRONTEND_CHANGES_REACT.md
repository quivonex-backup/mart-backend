# React frontend handoff — buyer checkout

Audience: React website developer implementing the buyer-facing multi-company checkout.

Base URL is the configured API host. Send the buyer access token on protected requests:

```http
Authorization: Bearer <BUYER_ACCESS_TOKEN>
Content-Type: application/json
```

## Buyer flow

### 1. Preview shipping with the exact cart quantities

```http
POST /shipping/shipping-rates/
```

```json
{
  "address_id": 16,
  "payment_method": "PREPAID",
  "items": [
    { "product_id": 73, "quantity": 2 },
    { "product_id": 61, "quantity": 1 }
  ]
}
```

This endpoint now requires the buyer's `Authorization: Bearer` token and only accepts an `address_id` that belongs to that buyer (HTTP 401 without a token, 404 for someone else's address); it is limited to 30 requests per minute per user (HTTP 429). Use the same `address_id`, `payment_method`, product IDs, and quantities in checkout. `product_ids` remains supported for legacy callers, but it treats every listed product as quantity one. The rate API and checkout now both choose the recommended available surface courier (falling back to the first surface courier) and use the same freight/COD fee calculation. Package estimation adds unit weights, uses the largest product footprint, and stacks unit heights; it does not multiply the shipping fee by the number of products.

### 2. Create checkout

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

The backend creates one child order per company and calculates a separate pickup quote for each seller. Render the returned decimal string fields (`subtotal`, `shipping_charge`, `total_amount`) and seller breakdown from the response. Keep `checkout_id` for payment and status refresh.

For COD, send `"payment_method": "COD"`. Checkout creation only creates local order records; Shiprocket is not called yet.

### 3. Prepaid payment

```http
POST /payment/razorpay/create-order/
```

```json
{ "checkout_id": <CHECKOUT_ID> }
```

Open Razorpay only after this returns success. Use `data.key_id`, `data.razorpay_order_id`, `data.amount` (paise), and `data.currency`. Do not calculate the charge in React.

After Razorpay’s success callback, send its actual values to the server:

```http
POST /payment/razorpay/verify-payment/
```

```json
{
  "checkout_id": <CHECKOUT_ID>,
  "razorpay_order_id": "<CALLBACK_ORDER_ID>",
  "razorpay_payment_id": "<CALLBACK_PAYMENT_ID>",
  "razorpay_signature": "<CALLBACK_SIGNATURE>"
}
```

Do not show payment as successful until backend verification returns success. A verified payment remains **awaiting admin confirmation**; the backend does not create a Shiprocket shipment during payment verification. Do not prompt the buyer to pay again because shipment/AWB is not present yet.

### 4. Refresh buyer status

```http
POST /shipping/checkout-detail/
```

```json
{ "checkout_id": <CHECKOUT_ID> }
```

Use this response after payment and when the buyer reopens order details. Each order includes `admin_confirmed`, `admin_confirmed_at`, `status`, and `shipment`. Show “Awaiting admin confirmation” while `admin_confirmed` is false. Show AWB/tracking only when shipment data exists.

## UI behavior

- Display each seller as a separate child order/shipment group.
- Use backend amounts as the source of truth; format them as INR.
- Disable duplicate payment requests while API/Razorpay work is pending.
- Handle API errors using the backend `message` and preserve per-company context.
- A successful order/payment response does not mean the shipment is already created.
- Invoice/label amounts are under backend verification. Do not describe the current Shiprocket document as a finalized seller tax invoice until that check is complete.

## Example URLs on local development

- `POST http://127.0.0.1:8000/shipping/multi-company-checkout/`
- `POST http://127.0.0.1:8000/payment/razorpay/create-order/`
- `POST http://127.0.0.1:8000/payment/razorpay/verify-payment/`
- `POST http://127.0.0.1:8000/shipping/checkout-detail/`
