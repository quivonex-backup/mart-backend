import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from accounts.models import User
from company.models import Company
from order.models import Address
from payment.models import RazorpayPayment, RazorpayRefund
from payment.views import RazorpayRefundAPIView, RazorpayRefundListAPIView, RazorpayWebhookAPIView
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


class RazorpayRefundTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin = User.objects.create_user(username="ra", email="ra@example.test", password="x-pass-123", is_staff=True)
        self.buyer = User.objects.create_user(username="rb", email="rb@example.test", password="x-pass-123")
        address = Address.objects.create(
            user=self.buyer, full_name="B", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        company = Company.objects.create(name="RF Co", pincode="400001", pickup_location="p")
        product = Product.objects.create(company=company, name="P", price=Decimal("10"), final_price=Decimal("10"), is_active=True)
        self.checkout = ShipCheckout.objects.create(
            checkout_number="QNXCRF", user=self.buyer, address=address, payment_method="PREPAID",
            subtotal=Decimal("100"), total_amount=Decimal("100"), payment_status=True,
        )
        self.orders = [
            ShipOrder.objects.create(
                order_number=f"QNXRF{i}", checkout=self.checkout, user=self.buyer, company=company,
                product=product, address=address, quantity=1, payment_method="PREPAID", payment_status=True,
                subtotal=Decimal("50"), total_amount=Decimal("50.50") if i == 0 else Decimal("49.50"),
                status="CANCELLED",
            ) for i in range(2)
        ]
        self.payment = RazorpayPayment.objects.create(
            order=self.orders[0], checkout=self.checkout, razorpay_order_id="order_RF",
            razorpay_payment_id="pay_RF", amount=Decimal("100.00"), status="success",
        )

    def refund(self, order, user=None, **extra):
        request = self.factory.post("/payment/razorpay/refund/", {"order_id": order.id, **extra}, format="json")
        force_authenticate(request, user=user or self.admin)
        return RazorpayRefundAPIView.as_view()(request)

    @patch("payment.services.refunds._razorpay_client")
    def test_admin_refund_sends_exact_amount_and_records_it(self, client):
        client.return_value.payment.refund.return_value = {"id": "rfnd_1", "status": "processed"}

        response = self.refund(self.orders[0], reason="buyer cancelled")

        self.assertEqual(response.status_code, 201)
        args = client.return_value.payment.refund.call_args.args
        self.assertEqual(args[0], "pay_RF")
        self.assertEqual(args[1]["amount"], 5050)
        refund = RazorpayRefund.objects.get()
        self.assertEqual((refund.status, refund.razorpay_refund_id, refund.requested_by), ("processed", "rfnd_1", self.admin))
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "success")  # only half refunded

    @patch("payment.services.refunds._razorpay_client")
    def test_payment_becomes_refunded_when_everything_is_refunded(self, client):
        client.return_value.payment.refund.return_value = {"id": "rfnd_x", "status": "processed"}
        self.refund(self.orders[0])
        client.return_value.payment.refund.return_value = {"id": "rfnd_y", "status": "processed"}
        self.refund(self.orders[1])
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "refunded")

    @patch("payment.services.refunds._razorpay_client")
    def test_second_refund_for_same_order_is_blocked(self, client):
        client.return_value.payment.refund.return_value = {"id": "rfnd_1", "status": "pending"}
        self.assertEqual(self.refund(self.orders[0]).status_code, 201)
        self.assertEqual(self.refund(self.orders[0]).status_code, 409)
        self.assertEqual(client.return_value.payment.refund.call_count, 1)

    @patch("payment.services.refunds._razorpay_client")
    def test_only_admin_and_only_cancelled_paid_prepaid_orders(self, client):
        self.assertEqual(self.refund(self.orders[0], user=self.buyer).status_code, 403)
        ShipOrder.objects.filter(pk=self.orders[0].pk).update(status="CONFIRMED")
        self.assertEqual(self.refund(self.orders[0]).status_code, 409)
        ShipOrder.objects.filter(pk=self.orders[1].pk).update(payment_status=False)
        self.assertEqual(self.refund(self.orders[1]).status_code, 400)
        client.return_value.payment.refund.assert_not_called()

    @patch("payment.services.refunds._razorpay_client")
    def test_rejected_refund_is_marked_failed_and_can_be_retried(self, client):
        import razorpay
        client.return_value.payment.refund.side_effect = razorpay.errors.BadRequestError("nope")
        self.assertEqual(self.refund(self.orders[0]).status_code, 400)
        self.assertEqual(RazorpayRefund.objects.get().status, "failed")

        client.return_value.payment.refund.side_effect = None
        client.return_value.payment.refund.return_value = {"id": "rfnd_2", "status": "pending"}
        self.assertEqual(self.refund(self.orders[0]).status_code, 201)

    @patch("payment.services.refunds._razorpay_client")
    def test_unknown_outcome_keeps_order_blocked_until_admin_checks(self, client):
        client.return_value.payment.refund.side_effect = TimeoutError("timeout")
        self.assertEqual(self.refund(self.orders[0]).status_code, 502)
        self.assertEqual(RazorpayRefund.objects.get().status, "pending")
        self.assertEqual(self.refund(self.orders[0]).status_code, 409)

    @override_settings(RAZORPAY_WEBHOOK_SECRET=SECRET)
    def test_webhook_refund_events_update_the_refund(self):
        RazorpayRefund.objects.create(payment=self.payment, order=self.orders[0], amount=Decimal("50.50"),
                                      razorpay_refund_id="rfnd_w", status="pending")

        def send(event):
            body = json.dumps({"event": event, "payload": {"refund": {"entity": {"id": "rfnd_w"}}}}).encode()
            sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
            request = self.factory.generic("POST", "/payment/razorpay/webhook/", body,
                                           content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
            return RazorpayWebhookAPIView.as_view()(request)

        self.assertEqual(send("refund.processed").status_code, 200)
        self.assertEqual(RazorpayRefund.objects.get().status, "processed")
        send("refund.failed")
        self.assertEqual(RazorpayRefund.objects.get().status, "failed")

    @patch("payment.services.refunds._razorpay_client")
    def test_list_shows_orders_awaiting_refund(self, client):
        request = self.factory.post("/payment/razorpay/refunds/", {}, format="json")
        force_authenticate(request, user=self.admin)
        data = RazorpayRefundListAPIView.as_view()(request).data["data"]
        self.assertEqual(len(data["awaiting_refund"]), 2)
        self.assertEqual(data["refunds"], [])

    @patch("payment.services.refunds._razorpay_client")
    def test_refund_of_returned_order_takes_back_commission_once(self, client):
        from commission.models import CompanyWallet, WalletTransaction
        wallet = CompanyWallet.objects.create(company=self.orders[0].company, balance=Decimal("100.00"))
        WalletTransaction.objects.create(wallet=wallet, order=self.orders[0], transaction_type="CREDIT",
                                         amount=Decimal("45.00"))
        ShipOrder.objects.filter(pk=self.orders[0].pk).update(status="RETURNED")
        client.return_value.payment.refund.return_value = {"id": "rfnd_c", "status": "processed"}

        self.assertEqual(self.refund(self.orders[0]).status_code, 201)

        wallet.refresh_from_db()
        self.assertEqual(wallet.balance, Decimal("55.00"))
        self.assertEqual(WalletTransaction.objects.filter(order=self.orders[0], transaction_type="DEBIT").count(), 1)

    @patch("payment.services.refunds._razorpay_client")
    def test_commission_is_kept_while_refund_is_only_pending_then_reversed_on_webhook(self, client):
        from commission.models import CompanyWallet, WalletTransaction
        wallet = CompanyWallet.objects.create(company=self.orders[0].company, balance=Decimal("100.00"))
        WalletTransaction.objects.create(wallet=wallet, order=self.orders[0], transaction_type="CREDIT",
                                         amount=Decimal("45.00"))
        ShipOrder.objects.filter(pk=self.orders[0].pk).update(status="RETURNED")
        client.return_value.payment.refund.return_value = {"id": "rfnd_p", "status": "pending"}
        self.refund(self.orders[0])
        wallet.refresh_from_db()
        self.assertEqual(wallet.balance, Decimal("100.00"))

        with override_settings(RAZORPAY_WEBHOOK_SECRET=SECRET):
            body = json.dumps({"event": "refund.processed", "payload": {"refund": {"entity": {"id": "rfnd_p"}}}}).encode()
            sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
            request = self.factory.generic("POST", "/payment/razorpay/webhook/", body,
                                           content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
            self.assertEqual(RazorpayWebhookAPIView.as_view()(request).status_code, 200)

        wallet.refresh_from_db()
        self.assertEqual(wallet.balance, Decimal("55.00"))


class PaymentSettingAccessTests(TestCase):
    """Only admins may change what companies and buyers pay."""

    def setUp(self):
        from payment.views import CreatePaymentSettingAPIView, UpdateCompanyRegistrationAmountAPIView
        self.views = (CreatePaymentSettingAPIView, UpdateCompanyRegistrationAmountAPIView)
        self.factory = APIRequestFactory()
        self.plain = User.objects.create_user(username="ps", email="ps@example.test", password="x-pass-123")
        self.admin = User.objects.create_user(username="pd", email="pd@example.test", password="x-pass-123", is_staff=True)

    def call(self, view, user=None):
        request = self.factory.post("/x/", {"payment_type": "company_registration", "amount": "999"}, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return view.as_view()(request)

    def test_anonymous_and_non_admin_cannot_change_prices(self):
        from payment.models import PaymentSetting
        for view in self.views:
            self.assertIn(self.call(view).status_code, (401, 403), view.__name__)
            self.assertEqual(self.call(view, self.plain).status_code, 403, view.__name__)
        self.assertEqual(PaymentSetting.objects.count(), 0)

    def test_admin_passes_the_gate(self):
        for view in self.views:
            self.assertNotIn(self.call(view, self.admin).status_code, (401, 403), view.__name__)

