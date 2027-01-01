# Flutter admin handoff — order review and Shiprocket fulfillment

Audience: Flutter admin application developer implementing order review and shipment actions.

Use the configured API host and an authenticated admin/staff account. Admin endpoints accept a Django staff/superuser or a user whose role name is `Admin`. Include the JWT:

```http
Authorization: Bearer <ADMIN_ACCESS_TOKEN>
Content-Type: application/json
```

## Admin workflow

### 1. Load orders for review

```http
POST /shipping/ship-orders/
```

```json
{}
```

The response contains COD orders and paid prepaid orders, including each company child order. Show payment method/status, company, items, buyer address, pickup location/pincode, delivery pincode, totals, `admin_confirmed`, and any existing shipment. Unpaid prepaid orders cannot be confirmed through the Shiprocket creation route.

### 2. Confirm/create the Shiprocket order for each child

Call once per company `order_id`:

```http
POST /shipping/shiprocket-create-order/
```

```json
{ "order_id": <CHILD_ORDER_ID> }
```

For a two-company checkout, make two calls. On success, the endpoint records admin confirmation and returns the Shiprocket response nested under `shiprocket_response`. Read `shiprocket_response.shipment_id` from that response.

The backend sends all `ShipOrderItem` entries to Shiprocket, including quantity, stored selling price, product GST percent/HSN where available, shipping charge, and COD collectible amount for COD orders. Validate the displayed invoice/label against the order before treating its tax details as final; invoice behavior is still being manually checked.

### 3. Assign AWB

After successful order creation, call once per returned shipment ID:

```http
POST /shipping/assign-awb/
```

```json
{ "shipment_id": "<SHIPMENT_ID_FROM_CREATE_RESPONSE>" }
```

Show the company-specific AWB result. If assignment fails, show the response stage/reason and allow the admin to resolve/retry; do not mark that shipment as ready until an AWB is confirmed.

### 4. Verify final buyer-visible state

Buyer checkout detail is:

```http
POST /shipping/checkout-detail/
```

```json
{ "checkout_id": <CHECKOUT_ID> }
```

It returns `admin_confirmed`, `admin_confirmed_at`, and shipment/AWB/tracking details per child order.

## Security and failure behavior

- The order list, Shiprocket order creation, and AWB assignment require admin/staff access. Non-admin requests should receive HTTP 403.
- A prepaid child order must have `payment_status: true` before Shiprocket order creation.
- AWB assignment is blocked until the child order is admin-confirmed.
- Keep each child’s status separate because every company has its own pickup and shipment.
- Admin rejection and automatic Razorpay refund are not implemented. Do not mark an order rejected/refunded in the UI unless an authorized backend flow is added.

## Example local URLs

- `POST http://127.0.0.1:8000/shipping/ship-orders/`
- `POST http://127.0.0.1:8000/shipping/shiprocket-create-order/`
- `POST http://127.0.0.1:8000/shipping/assign-awb/`
