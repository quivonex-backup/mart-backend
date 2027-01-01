import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory

from accounts.models import User
from company.models import Company
from order.models import Address
from payment.models import RazorpayPayment
from payment.views import RazorpayWebhookAPIView
from product.models import Product
from shiprocket.models import ShipCheckout, ShipOrder, ShipOrderItem, Shipment

SECRET = "whsec_test_secret"


@override_settings(RAZORPAY_WEBHOOK_SECRET=SECRET)
class RazorpayWebhookTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        user = User.objects.create_user(username="wh", email="wh@example.test", password="x-pass-123")
        address = Address.objects.create(
            user=user, full_name="B", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        company = Company.objects.create(name="WH Co", pincode="400001", pickup_location="p")
        product = Product.objects.create(
            company=company, name="P", price=Decimal("10"), final_price=Decimal("10"), is_active=True,
        )
        self.checkout = ShipCheckout.objects.create(
            checkout_number="QNXCWH", user=user, address=address, payment_method="PREPAID",
            subtotal=Decimal("100"), shipping_charge=Decimal("20"), total_amount=Decimal("120"),
        )
        self.orders = [
            ShipOrder.objects.create(
                order_number=f"QNXWH{i}", checkout=self.checkout, user=user, company=company,
                product=product, address=address, quantity=1, payment_method="PREPAID",
                subtotal=Decimal("10"), shipping_charge=Decimal("0"), total_amount=Decimal("10"),
            ) for i in range(2)
        ]
        self.payment = RazorpayPayment.objects.create(
            order=self.orders[0], checkout=self.checkout, razorpay_order_id="order_X1",
            amount=Decimal("120.00"), status="created",
        )

    def post(self, event, entity=None, secret=SECRET, signature=None):
        body = json.dumps({"event": event, "payload": {"payment": {"entity": entity or {}}}}).encode()
        if signature is None:
            signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        request = self.factory.generic(
            "POST", "/payment/razorpay/webhook/", body, content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
        )
        return RazorpayWebhookAPIView.as_view()(request)

    def captured(self, **overrides):
        entity = {"id": "pay_1", "order_id": "order_X1", "status": "captured",
                  "currency": "INR", "amount": 12000, "method": "upi"}
        entity.update(overrides)
        return entity

    def test_bad_signature_is_rejected_and_nothing_changes(self):
        response = self.post("payment.captured", self.captured(), signature="deadbeef")
        self.assertEqual(response.status_code, 400)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "created")

    @override_settings(RAZORPAY_WEBHOOK_SECRET="")
    def test_unconfigured_secret_refuses_requests(self):
        self.assertEqual(self.post("payment.captured", self.captured(), secret="x").status_code, 503)

    def test_captured_payment_marks_checkout_and_every_order_paid(self):
        response = self.post("payment.captured", self.captured())
        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.checkout.refresh_from_db()
        self.assertEqual(self.payment.status, "success")
        self.assertEqual(self.payment.razorpay_payment_id, "pay_1")
        self.assertEqual(self.payment.payment_method, "upi")
        self.assertTrue(self.checkout.payment_status)
        self.assertTrue(all(ShipOrder.objects.filter(checkout=self.checkout).values_list("payment_status", flat=True)))

    def test_replayed_event_is_harmless(self):
        self.post("payment.captured", self.captured())
        response = self.post("order.paid", self.captured())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["message"], "already recorded")
        self.assertEqual(RazorpayPayment.objects.count(), 1)

    def test_amount_mismatch_is_not_recorded(self):
        self.post("payment.captured", self.captured(amount=100))
        self.payment.refresh_from_db()
        self.checkout.refresh_from_db()
        self.assertEqual(self.payment.status, "created")
        self.assertFalse(self.checkout.payment_status)

    def test_uncaptured_payment_is_not_recorded(self):
        self.post("payment.captured", self.captured(status="authorized"))
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "created")

    def test_unknown_razorpay_order_is_acknowledged_and_ignored(self):
        response = self.post("payment.captured", self.captured(order_id="order_OTHER"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("ignored", response.data["message"])

    def test_failed_event_marks_failed_but_never_downgrades_success(self):
        self.post("payment.failed", {"id": "pay_9", "order_id": "order_X1",
                                     "error_code": "BAD_REQUEST_ERROR", "error_description": "declined"})
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "failed")
        self.assertEqual(self.payment.error_description, "declined")

        self.post("payment.captured", self.captured())
        self.post("payment.failed", {"id": "pay_9", "order_id": "order_X1"})
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "success")

    def test_second_payment_cannot_replace_a_recorded_one(self):
        self.post("payment.captured", self.captured())
        self.post("payment.captured", self.captured(id="pay_2"))
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.razorpay_payment_id, "pay_1")

    def test_unrelated_event_is_acknowledged(self):
        self.assertEqual(self.post("refund.created", {}).status_code, 200)

    @override_settings(SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True)
    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_webhook_payment_creates_shiprocket_orders_when_enabled(self, create_order):
        create_order.side_effect = [
            {"status_code": 1, "order_id": 1, "shipment_id": "SR-1"},
            {"status_code": 1, "order_id": 2, "shipment_id": "SR-2"},
        ]
        product = self.orders[0].product
        Product.objects.filter(pk=product.pk).update(weight="1", length="10", width="10", height="10")
        for order in self.orders:
            ShipOrderItem.objects.create(order=order, product=product, quantity=1,
                                         price=Decimal("10"), total=Decimal("10"))

        self.post("payment.captured", self.captured())
        self.post("order.paid", self.captured())  # replay must not create again

        self.assertEqual(Shipment.objects.count(), 2)
        self.assertEqual(create_order.call_count, 2)
        self.assertTrue(all(o.admin_confirmed for o in ShipOrder.objects.filter(checkout=self.checkout)))

    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_webhook_does_not_create_shiprocket_orders_by_default(self, create_order):
        self.post("payment.captured", self.captured())
        create_order.assert_not_called()

