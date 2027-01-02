# CHANGES.md — current iteration only

## Iteration: 38 — Secure the Shiprocket operations (2027-01-02)

Goal: AUDIT C1 — Shiprocket actions and all-orders lists were public. Anyone could mark any order DELIVERED (which lets commission be paid), print labels/manifests, request or cancel pickups, create return shipments, or list every buyer's orders including UPI IDs.

Files changed:
- `shiprocket/views.py`:
  - **Admin only** (JWT + `IsPlatformAdmin`): `GenerateLabelAPIView`, `GenerateManifestAPIView`, `DownloadManifestAPIView`, `PickupRequestAPIView`, `CancelPickupAPIView`, `ManualOrderDeliveredAPIView` (`order/manual-delivered/`), `ReturnShiprocketOrderAPIView` (`return-order/create-shipment/`), `PrepaidCancelledOrderListAPIView`, `ReturnShiprocketOrderListAPIView`, `ShipmentListAPIView`, `DeliveredProductsListAPIView`, `PackingMaterialEnquiryListAPIView`.
  - `TrackShipmentAPIView` (`track-shipment/`): login required, and only the buyer, the seller company's owner or an admin (else 403 `You are not allowed to track this shipment.`). It also saves the fetched tracking status, so it was a public write.
  - `ShippingRateLocationAPIView` (`api/shiprocket/shipping-rates/`, pincode/weight estimate): left public on purpose (product-page estimate) but now throttled (30/min per user or IP, 429).
  - Logic and responses are unchanged.
- `shiprocket/tests.py` — 5 tests (every admin view rejects anonymous/buyer/company owner and lets an admin through; anonymous cannot mark delivered, admin can; tracking limited to buyer/company owner/admin).
- `PUBLIC_ENDPOINTS.md` regenerated (230 -> 217 public), `AUDIT.md`, `FRONTEND_UPDATES.md`, this file.

Behaviour impact: the 12 admin URLs need `Authorization: Bearer <admin token>` (anonymous 401, others 403). `track-shipment/` needs a token. Anything that called these without a login (for example a company screen that prints labels or lists its delivered products) will now fail: company-side screens should use the company-scoped endpoints (`company-return-orders` etc.) or be added as an owner-scoped variant on request.
Migrations: none. Env vars: none.

Verification: `python manage.py test core product accounts admin_profile AI commission shiprocket payment order state` — 101 tests OK on SQLite; `manage.py check` clean. Not run against a live Shiprocket.

Still open (PUBLIC_ENDPOINTS.md): bank-details create/update/retrieve, marketing-partner wallet and order-commission, agreement list/download, enquiry lists and counts, master-data create/update/delete in `state/*` and `olx/*`, FCM test, `AI/admin/*`, PropertyUpdate/Approve.
