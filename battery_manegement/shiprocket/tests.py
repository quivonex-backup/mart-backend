from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from accounts.models import User
from company.models import Company
from order.models import Address
from product.models import Product
from shiprocket.models import ShipCheckout, ShipOrder, ShipOrderItem, Shipment
from shiprocket.views import (
    MultiCompanyCheckoutAPIView, ShipCheckoutDetailAPIView, AssignAWBAPIView,
    ShiprocketCreateOrderAPIView, ShippingRateAPIView,
)
from payment.models import RazorpayPayment
from payment.views import CreateRazorpayOrderAPIView, create_shiprocket_for_paid_order


class MultiCompanyCheckoutScenarioTests(TestCase):
    """Fixed-price scenarios for grouped orders and per-pickup totals."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="checkout-buyer", email="buyer@example.test", password="test-pass-123"
        )
        self.address = Address.objects.create(
            user=self.user, full_name="Test Buyer", mobile_no="9000000000",
            address_line1="1 Test Street", city="Pune", state="Maharashtra",
            district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company_a = Company.objects.create(
            name="Test Batteries A", pincode="400001", pickup_location="pickup-a"
        )
        self.company_b = Company.objects.create(
            name="Test Batteries B", pincode="500001", pickup_location="pickup-b"
        )
        self.product_a1 = self.make_product("Battery A1", self.company_a, "100.00")
        self.product_a2 = self.make_product("Battery A2", self.company_a, "50.00")
        self.product_b1 = self.make_product("Battery B1", self.company_b, "300.00")
        self.factory = APIRequestFactory()

    def make_product(self, name, company, price):
        return Product.objects.create(
            company=company, name=name, price=Decimal(price), final_price=Decimal(price),
            weight="1", length="10", width="10", height="10", is_active=True, stock_quantity=100,
        )

    def create_checkout(self, items, payment_method="PREPAID"):
        request = self.factory.post("/shipping/multi-company-checkout/", {
            "address_id": self.address.id,
            "payment_method": payment_method,
            "items": items,
        }, format="json")
        force_authenticate(request, user=self.user)
        return MultiCompanyCheckoutAPIView.as_view()(request)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_same_company_items_create_one_order_and_quantity_totals(self, quote):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 7, "courier_name": "Test Courier", "freight_charge": 10, "is_surface": True}
        ]}}
        response = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 2},
            {"product_id": self.product_a2.id, "quantity": 1},
        ])
        self.assertEqual(response.status_code, 201)
        data = response.data["data"]
        self.assertEqual(len(data["orders"]), 1)
        self.assertEqual(data["subtotal"], "250.00")
        self.assertEqual(data["shipping_charge"], "10.00")
        self.assertEqual(data["total_amount"], "260.00")
        self.assertEqual(ShipOrderItem.objects.count(), 2)
        self.assertEqual(quote.call_count, 1)
        self.assertEqual(quote.call_args.kwargs["weight"], 3.0)
        self.assertEqual(quote.call_args.kwargs["length"], 10.0)
        self.assertEqual(quote.call_args.kwargs["breadth"], 10.0)
        self.assertEqual(quote.call_args.kwargs["height"], 30.0)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_shipping_preview_and_checkout_use_one_surface_quote_for_three_units(self, quote):
        quote.return_value = {"data": {
            "recommended_courier_company_id": 9,
            "available_courier_companies": [
                {"courier_company_id": 3, "courier_name": "Air", "freight_charge": 18.80, "is_surface": False},
                {"courier_company_id": 9, "courier_name": "Surface", "freight_charge": 60.00, "is_surface": True},
            ],
        }}
        items = [{"product_id": self.product_a1.id, "quantity": 3}]

        rate_request = self.factory.post("/shipping/shipping-rates/", {
            "address_id": self.address.id,
            "payment_method": "PREPAID",
            "items": items,
        }, format="json")
        force_authenticate(rate_request, user=self.user)
        rate_response = ShippingRateAPIView.as_view()(rate_request)

        self.assertEqual(rate_response.status_code, 200)
        self.assertEqual(rate_response.data["total_shipping_charge"], 60.0)
        self.assertEqual(
            rate_response.data["companies"][0]["recommended_courier_company_id"], 9
        )
        self.assertEqual(quote.call_args.kwargs["weight"], 3.0)
        self.assertEqual(quote.call_args.kwargs["length"], 10.0)
        self.assertEqual(quote.call_args.kwargs["breadth"], 10.0)
        self.assertEqual(quote.call_args.kwargs["height"], 30.0)

        checkout_response = self.create_checkout(items)
        self.assertEqual(checkout_response.status_code, 201)
        self.assertEqual(checkout_response.data["data"]["shipping_charge"], "60.00")
        self.assertEqual(quote.call_count, 2)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_different_companies_use_separate_pickups_and_grand_total(self, quote):
        quote.side_effect = [
            {"data": {"available_courier_companies": [
                {"courier_company_id": 7, "courier_name": "Courier A", "freight_charge": 10, "is_surface": True}
            ]}},
            {"data": {"available_courier_companies": [
                {"courier_company_id": 8, "courier_name": "Courier B", "freight_charge": 20, "is_surface": True}
            ]}},
        ]
        response = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 2},
            {"product_id": self.product_b1.id, "quantity": 1},
        ])
        self.assertEqual(response.status_code, 201)
        data = response.data["data"]
        self.assertEqual(len(data["orders"]), 2)
        self.assertEqual(data["subtotal"], "500.00")
        self.assertEqual(data["shipping_charge"], "30.00")
        self.assertEqual(data["total_amount"], "530.00")
        self.assertEqual({call.kwargs["pickup_pincode"] for call in quote.call_args_list}, {"400001", "500001"})
        self.assertEqual(ShipCheckout.objects.get(id=data["checkout_id"]).orders.count(), 2)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_no_available_courier_creates_no_partial_checkout(self, quote):
        quote.return_value = {"data": {"available_courier_companies": []}}
        response = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 1},
        ])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ShipCheckout.objects.count(), 0)
        self.assertEqual(ShipOrder.objects.count(), 0)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_checkout_detail_returns_order_items_and_rejects_other_users(self, quote):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 7, "courier_name": "Test Courier", "freight_charge": 10, "is_surface": True}
        ]}}
        created = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 2},
            {"product_id": self.product_a2.id, "quantity": 1},
        ])
        checkout_id = created.data["data"]["checkout_id"]
        request = self.factory.post("/shipping/checkout-detail/", {"checkout_id": checkout_id}, format="json")
        force_authenticate(request, user=self.user)
        response = ShipCheckoutDetailAPIView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["data"]["orders"][0]["items"]), 2)
        self.assertFalse(response.data["data"]["orders"][0]["admin_confirmed"])
        self.assertEqual(response.data["data"]["total_amount"], "260.00")

        other_user = User.objects.create_user(
            username="another-buyer", email="another@example.test", password="test-pass-123"
        )
        denied_request = self.factory.post("/shipping/checkout-detail/", {"checkout_id": checkout_id}, format="json")
        force_authenticate(denied_request, user=other_user)
        denied = ShipCheckoutDetailAPIView.as_view()(denied_request)
        self.assertEqual(denied.status_code, 404)

    @patch("payment.views.create_shiprocket_for_paid_order")
    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_cod_adds_cod_fee_and_attempts_each_company_shipment(self, quote, create_shipment):
        quote.side_effect = [
            {"data": {"available_courier_companies": [
                {"courier_company_id": 7, "courier_name": "Courier A", "freight_charge": 10, "cod_charges": 3, "is_surface": True}
            ]}},
            {"data": {"available_courier_companies": [
                {"courier_company_id": 8, "courier_name": "Courier B", "freight_charge": 20, "cod_charges": 4, "is_surface": True}
            ]}},
        ]
        create_shipment.return_value = {"success": True, "shipment_id": "mock-shipment"}
        response = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 1},
            {"product_id": self.product_b1.id, "quantity": 1},
        ], payment_method="COD")
        self.assertEqual(response.status_code, 201)
        data = response.data["data"]
        self.assertEqual(data["shipping_charge"], "37.00")
        self.assertEqual(data["total_amount"], "437.00")
        self.assertEqual(data["shipments"], [])
        self.assertEqual(create_shipment.call_count, 0)

    @patch("shiprocket.views.ShiprocketService.assign_awb")
    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_awb_retry_uses_refreshed_alternative_courier(self, create_shiprocket_order, quote, assign_awb):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 10, "courier_name": "Unavailable Courier", "freight_charge": 10, "is_surface": True}
        ]}}
        create_response = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 1},
        ])
        order = ShipOrder.objects.get(id=create_response.data["data"]["orders"][0]["order_id"])
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        order.admin_confirmed = True
        order.save(update_fields=["admin_confirmed"])
        shipment = Shipment.objects.create(order=order, shipment_id="ship-qa-1")
        assign_awb.side_effect = [
            {"awb_assign_status": 0, "response": {"data": {"awb_assign_error": "courier unavailable"}}},
            {"awb_assign_status": 1, "response": {"data": {
                "awb_code": "AWB-TEST-1", "courier_company_id": 11,
                "courier_name": "Available Courier", "freight_charges": 12,
            }}},
        ]
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 11, "courier_name": "Available Courier", "freight_charge": 10, "is_surface": True}
        ]}}
        request = self.factory.post("/shipping/assign-awb/", {"shipment_id": shipment.shipment_id}, format="json")
        force_authenticate(request, user=self.user)
        response = AssignAWBAPIView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        shipment.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(shipment.awb_code, "AWB-TEST-1")
        self.assertEqual(order.courier_id, 11)
        self.assertEqual(Shipment.objects.filter(order=order).count(), 1)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_non_admin_cannot_confirm_order_with_shiprocket(self, quote):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 7, "courier_name": "Courier A", "freight_charge": 10, "is_surface": True}
        ]}}
        created = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 1},
        ], payment_method="COD")
        order_id = created.data["data"]["orders"][0]["order_id"]
        request = self.factory.post(
            "/shipping/shiprocket-create-order/", {"order_id": order_id}, format="json"
        )
        force_authenticate(request, user=self.user)

        response = ShiprocketCreateOrderAPIView.as_view()(request)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(ShipOrder.objects.get(id=order_id).admin_confirmed)
        self.assertFalse(Shipment.objects.filter(order_id=order_id).exists())

    @patch("shiprocket.views.ShiprocketService.create_order")
    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_admin_shiprocket_confirmation_sends_every_order_item(self, quote, create_shiprocket):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 7, "courier_name": "Courier A", "freight_charge": 10, "is_surface": True}
        ]}}
        self.product_a1.GST_percent = Decimal("18.00")
        self.product_a1.HSN_code = "85071000"
        self.product_a1.save()
        created = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 2},
            {"product_id": self.product_a2.id, "quantity": 1},
        ], payment_method="COD")
        order_id = created.data["data"]["orders"][0]["order_id"]
        admin_user = User.objects.create_user(
            username="ship-admin", email="ship-admin@example.test", password="test-pass-123", is_staff=True
        )
        create_shiprocket.return_value = {"status_code": 1, "order_id": 901, "shipment_id": "admin-ship-1"}
        request = self.factory.post(
            "/shipping/shiprocket-create-order/", {"order_id": order_id}, format="json"
        )
        force_authenticate(request, user=admin_user)

        response = ShiprocketCreateOrderAPIView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        payload = create_shiprocket.call_args.args[0]
        self.assertEqual(len(payload["order_items"]), 2)
        self.assertEqual([item["units"] for item in payload["order_items"]], [2, 1])
        self.assertEqual(payload["order_items"][0]["tax"], 18.0)
        self.assertEqual(payload["order_items"][0]["hsn"], "85071000")
        self.assertEqual(payload["sub_total"], "286.00")
        self.assertEqual(payload["shipping_charges"], 10.0)
        self.assertEqual(payload["cod_amount"], "296.00")
        self.assertEqual(payload["weight"], 3.0)
        self.assertEqual(payload["length"], 10.0)
        self.assertEqual(payload["breadth"], 10.0)
        self.assertEqual(payload["height"], 30.0)
        order = ShipOrder.objects.get(id=order_id)
        self.assertTrue(order.admin_confirmed)
        self.assertEqual(order.admin_confirmed_by_id, admin_user.id)

    @patch("state.services.shiprocket.ShiprocketService.assign_awb")
    @patch("state.services.shiprocket.ShiprocketService.create_order")
    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_retry_recreates_locally_cancelled_unpaid_shipment(
        self, quote, create_order, assign_awb
    ):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 7, "courier_name": "Test Courier", "freight_charge": 10, "is_surface": True}
        ]}}
        created = self.create_checkout([
            {"product_id": self.product_a1.id, "quantity": 1},
        ])
        order = ShipOrder.objects.get(id=created.data["data"]["orders"][0]["order_id"])
        order.status = "CANCELLED"
        order.save(update_fields=["status"])
        Shipment.objects.create(
            order=order,
            shiprocket_order_id="old-sr-order",
            shipment_id="old-shipment",
            status="ORDER_CANCELLED",
            pickup_status="CANCELLED",
        )
        create_order.return_value = {
            "status_code": "1", "order_id": 9001, "shipment_id": "fresh-shipment"
        }
        assign_awb.return_value = {"awb_assign_status": 1, "response": {"data": {
            "awb_code": "FRESH-AWB", "courier_company_id": 7, "courier_name": "Test Courier"
        }}}

        result = create_shiprocket_for_paid_order(order, require_payment=False)

        self.assertTrue(result["success"])
        shipment = Shipment.objects.get(order=order)
        order.refresh_from_db()
        self.assertEqual(shipment.shipment_id, "fresh-shipment")
        self.assertEqual(shipment.awb_code, "FRESH-AWB")
        self.assertEqual(order.status, "CONFIRMED")
        self.assertEqual(create_order.call_count, 1)


class CheckoutStockTests(TestCase):
    """Stock is reserved at checkout and given back once on cancellation."""

    QUOTE = {"data": {"available_courier_companies": [
        {"courier_company_id": 7, "courier_name": "Test Courier", "freight_charge": 10, "is_surface": True}
    ]}}

    def setUp(self):
        from shiprocket.views import CancelOrderAPIView
        self.cancel_view = CancelOrderAPIView
        self.user = User.objects.create_user(
            username="stock-buyer", email="stock@example.test", password="test-pass-123"
        )
        self.address = Address.objects.create(
            user=self.user, full_name="Test Buyer", mobile_no="9000000000",
            address_line1="1 Test Street", city="Pune", state="Maharashtra",
            district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(
            name="Stock Batteries", pincode="400001", pickup_location="pickup-s"
        )
        self.p1 = self.make_product("Stock 1", 5)
        self.p2 = self.make_product("Stock 2", 1)
        self.factory = APIRequestFactory()

    def make_product(self, name, stock):
        return Product.objects.create(
            company=self.company, name=name, price=Decimal("100.00"),
            final_price=Decimal("100.00"), weight="1", length="10", width="10",
            height="10", is_active=True, stock_quantity=stock,
        )

    def checkout(self, items, payment_method="COD"):
        request = self.factory.post("/shipping/multi-company-checkout/", {
            "address_id": self.address.id, "payment_method": payment_method, "items": items,
        }, format="json")
        force_authenticate(request, user=self.user)
        return MultiCompanyCheckoutAPIView.as_view()(request)

    def stock(self, product):
        product.refresh_from_db()
        return product.stock_quantity

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_checkout_reserves_stock(self, quote):
        quote.return_value = self.QUOTE
        response = self.checkout([
            {"product_id": self.p1.id, "quantity": 2},
            {"product_id": self.p2.id, "quantity": 1},
        ])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.stock(self.p1), 3)
        self.assertEqual(self.stock(self.p2), 0)
        self.assertTrue(ShipOrder.objects.get().stock_reserved)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_insufficient_stock_rolls_everything_back(self, quote):
        quote.return_value = self.QUOTE
        response = self.checkout([
            {"product_id": self.p1.id, "quantity": 2},
            {"product_id": self.p2.id, "quantity": 2},
        ])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["product_id"], self.p2.id)
        self.assertEqual(response.data["available_stock"], 1)
        self.assertEqual(self.stock(self.p1), 5)
        self.assertEqual(self.stock(self.p2), 1)
        self.assertEqual(ShipOrder.objects.count(), 0)
        self.assertEqual(ShipCheckout.objects.count(), 0)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_cancel_releases_stock_once(self, quote):
        from shiprocket.stock import release_reserved_stock
        quote.return_value = self.QUOTE
        self.checkout([{"product_id": self.p1.id, "quantity": 2}])
        order = ShipOrder.objects.get()
        self.assertEqual(self.stock(self.p1), 3)

        request = self.factory.post("/shipping/cancel-order/", {"order_id": order.id}, format="json")
        force_authenticate(request, user=self.user)
        response = self.cancel_view.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.stock(self.p1), 5)
        order.refresh_from_db()
        self.assertFalse(order.stock_reserved)
        self.assertFalse(release_reserved_stock(order))
        self.assertEqual(self.stock(self.p1), 5)

    def test_order_without_reservation_is_not_credited(self):
        from shiprocket.stock import release_reserved_stock
        order = ShipOrder.objects.create(
            order_number="QNXOLD", user=self.user, company=self.company,
            product=self.p1, address=self.address, quantity=2, payment_method="COD",
            subtotal=Decimal("0"), shipping_charge=Decimal("0"), total_amount=Decimal("0"),
        )
        ShipOrderItem.objects.create(order=order, product=self.p1, quantity=2,
                                     price=Decimal("100"), total=Decimal("200"))
        self.assertFalse(release_reserved_stock(order))
        self.assertEqual(self.stock(self.p1), 5)


class CancelOrderAccessTests(TestCase):
    """Only the buyer, the company owner or an admin may cancel an order."""

    def setUp(self):
        from shiprocket.views import CancelOrderAPIView
        self.view = CancelOrderAPIView.as_view()
        self.factory = APIRequestFactory()
        self.buyer = User.objects.create_user(username="buyer", email="b@example.test", password="x-pass-123")
        self.owner = User.objects.create_user(username="owner", email="o@example.test", password="x-pass-123")
        self.other = User.objects.create_user(username="other", email="x@example.test", password="x-pass-123")
        self.admin = User.objects.create_user(username="admin", email="a@example.test", password="x-pass-123", is_staff=True)
        self.address = Address.objects.create(
            user=self.buyer, full_name="Buyer", mobile_no="9000000000",
            address_line1="1 St", city="Pune", state="MH", district="Pune",
            taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(
            name="Owner Co", user=self.owner, pincode="400001", pickup_location="p"
        )
        self.product = Product.objects.create(
            company=self.company, name="P", price=Decimal("10"), final_price=Decimal("10"), is_active=True,
        )

    def make_order(self, number):
        return ShipOrder.objects.create(
            order_number=number, user=self.buyer, company=self.company,
            product=self.product, address=self.address, quantity=1, payment_method="COD",
            subtotal=Decimal("10"), shipping_charge=Decimal("0"), total_amount=Decimal("10"),
        )

    def cancel(self, order, user=None):
        request = self.factory.post("/shipping/cancel-order/", {"order_id": order.id}, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return self.view(request)

    def test_anonymous_is_rejected_and_order_untouched(self):
        order = self.make_order("QNXANON")
        self.assertIn(self.cancel(order).status_code, (401, 403))
        order.refresh_from_db()
        self.assertNotEqual(order.status, "CANCELLED")

    def test_unrelated_user_is_forbidden(self):
        order = self.make_order("QNXOTHER")
        self.assertEqual(self.cancel(order, self.other).status_code, 403)
        order.refresh_from_db()
        self.assertNotEqual(order.status, "CANCELLED")

    def test_buyer_company_owner_and_admin_can_cancel(self):
        for number, user in (("QNXB", self.buyer), ("QNXO", self.owner), ("QNXA", self.admin)):
            order = self.make_order(number)
            self.assertEqual(self.cancel(order, user).status_code, 200, number)
            order.refresh_from_db()
            self.assertEqual(order.status, "CANCELLED")


class AdminShipmentGuardTests(TestCase):
    """Create-order and assign-awb must not repeat Shiprocket calls."""

    def setUp(self):
        from shiprocket.views import AssignAWBAPIView, ShiprocketCreateOrderAPIView
        self.create_view = ShiprocketCreateOrderAPIView.as_view()
        self.awb_view = AssignAWBAPIView.as_view()
        self.factory = APIRequestFactory()
        self.admin = User.objects.create_user(username="adm", email="adm@example.test", password="x-pass-123", is_staff=True)
        self.buyer = User.objects.create_user(username="byr", email="byr@example.test", password="x-pass-123")
        self.address = Address.objects.create(
            user=self.buyer, full_name="Buyer", mobile_no="9000000000",
            address_line1="1 St", city="Pune", state="MH", district="Pune",
            taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(name="Guard Co", pincode="400001", pickup_location="p")
        self.product = Product.objects.create(
            company=self.company, name="P", price=Decimal("10"), final_price=Decimal("10"),
            weight="1", length="10", width="10", height="10", is_active=True,
        )
        self.order = ShipOrder.objects.create(
            order_number="QNXGUARD", user=self.buyer, company=self.company,
            product=self.product, address=self.address, quantity=1, payment_method="COD",
            subtotal=Decimal("10"), shipping_charge=Decimal("0"), total_amount=Decimal("10"),
            courier_id=7, courier_name="Test Courier",
        )
        ShipOrderItem.objects.create(order=self.order, product=self.product, quantity=1,
                                     price=Decimal("10"), total=Decimal("10"))

    def call(self, view, path, data):
        request = self.factory.post(path, data, format="json")
        force_authenticate(request, user=self.admin)
        return view(request)

    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_create_order_is_blocked_when_shipment_already_exists(self, create_order):
        Shipment.objects.create(order=self.order, shipment_id="SR-EXISTING", status="NEW")

        response = self.call(self.create_view, "/shipping/shiprocket-create-order/", {"order_id": self.order.id})

        self.assertEqual(response.status_code, 409)
        create_order.assert_not_called()
        self.order.refresh_from_db()
        self.assertFalse(self.order.admin_confirmed)

    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_second_create_order_call_does_not_reach_shiprocket(self, create_order):
        create_order.return_value = {"status_code": 1, "order_id": 1, "shipment_id": "SR-1"}
        path = "/shipping/shiprocket-create-order/"

        first = self.call(self.create_view, path, {"order_id": self.order.id})
        second = self.call(self.create_view, path, {"order_id": self.order.id})

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(create_order.call_count, 1)

    @patch("shiprocket.views.ShiprocketService.assign_awb")
    def test_assign_awb_is_idempotent_when_awb_exists(self, assign_awb):
        self.order.admin_confirmed = True
        self.order.save(update_fields=["admin_confirmed"])
        Shipment.objects.create(order=self.order, shipment_id="SR-2", awb_code="AWB123", status="AWB_ASSIGNED")

        response = self.call(self.awb_view, "/shipping/assign-awb/", {"shipment_id": "SR-2"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["already_assigned"])
        self.assertEqual(response.data["awb_code"], "AWB123")
        assign_awb.assert_not_called()


class AwbFallbackCourierTests(TestCase):
    """Fallback couriers must be surface, affordable and tried cheapest first."""

    def setUp(self):
        from shiprocket.views import AssignAWBAPIView
        self.view = AssignAWBAPIView.as_view()
        self.factory = APIRequestFactory()
        self.admin = User.objects.create_user(username="fb-adm", email="fbadm@example.test", password="x-pass-123", is_staff=True)
        self.buyer = User.objects.create_user(username="fb-byr", email="fbbyr@example.test", password="x-pass-123")
        address = Address.objects.create(
            user=self.buyer, full_name="Buyer", mobile_no="9000000000",
            address_line1="1 St", city="Pune", state="MH", district="Pune",
            taluka="Haveli", village="Pune", pincode="411001",
        )
        company = Company.objects.create(name="FB Co", pincode="400001", pickup_location="p")
        product = Product.objects.create(
            company=company, name="P", price=Decimal("10"), final_price=Decimal("10"),
            weight="1", length="10", width="10", height="10", is_active=True,
        )
        self.order = ShipOrder.objects.create(
            order_number="QNXFB", user=self.buyer, company=company, product=product,
            address=address, quantity=1, payment_method="PREPAID", subtotal=Decimal("10"),
            shipping_charge=Decimal("50"), total_amount=Decimal("60"),
            courier_id=1, courier_name="Quoted", admin_confirmed=True,
        )
        ShipOrderItem.objects.create(order=self.order, product=product, quantity=1,
                                     price=Decimal("10"), total=Decimal("10"))
        Shipment.objects.create(order=self.order, shipment_id="SR-FB")

    def run_assign(self, options, responses):
        with patch("shiprocket.views.ShiprocketService.check_serviceability") as quote, \
                patch("shiprocket.views.ShiprocketService.assign_awb") as assign:
            quote.return_value = {"data": {"available_courier_companies": options}}
            assign.side_effect = responses
            request = self.factory.post("/shipping/assign-awb/", {"shipment_id": "SR-FB"}, format="json")
            force_authenticate(request, user=self.admin)
            response = self.view(request)
            return response, assign

    @staticmethod
    def ok(courier_id):
        return {"awb_assign_status": 1, "response": {"data": {
            "awb_code": f"AWB{courier_id}", "courier_company_id": courier_id,
            "courier_name": f"C{courier_id}", "freight_charges": 40}}}

    FAIL = {"awb_assign_status": 0, "response": {"data": {"awb_assign_error": "unavailable"}}}

    def test_air_and_expensive_couriers_are_never_tried(self):
        options = [
            {"courier_company_id": 2, "courier_name": "Air", "freight_charge": 20, "is_surface": False},
            {"courier_company_id": 3, "courier_name": "Dear", "freight_charge": 80, "is_surface": True},
        ]
        response, assign = self.run_assign(options, [self.FAIL])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(assign.call_count, 1)
        skipped = [a["skipped"] for a in response.data["fallback_attempts"]]
        self.assertEqual(len(skipped), 2)

    def test_cheapest_affordable_surface_courier_is_tried_first(self):
        options = [
            {"courier_company_id": 4, "courier_name": "Mid", "freight_charge": 45, "is_surface": True},
            {"courier_company_id": 5, "courier_name": "Cheap", "freight_charge": 30, "is_surface": True},
        ]
        response, assign = self.run_assign(options, [self.FAIL, self.ok(5)])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(assign.call_args_list[1].kwargs["courier_company_id"], 5)
        self.order.refresh_from_db()
        self.assertEqual(self.order.courier_id, 5)


class ShippingRateAccessTests(TestCase):
    """shipping-rates needs a login and only accepts the caller's own address."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.factory = APIRequestFactory()
        self.user = User.objects.create_user(username="sr-me", email="me@example.test", password="x-pass-123")
        self.other = User.objects.create_user(username="sr-other", email="other@example.test", password="x-pass-123")
        self.address = Address.objects.create(
            user=self.user, full_name="Me", mobile_no="9000000000",
            address_line1="1 St", city="Pune", state="MH", district="Pune",
            taluka="Haveli", village="Pune", pincode="411001",
        )
        company = Company.objects.create(name="SR Co", pincode="400001", pickup_location="p")
        self.product = Product.objects.create(
            company=company, name="P", price=Decimal("10"), final_price=Decimal("10"),
            weight="1", length="10", width="10", height="10", is_active=True,
        )

    def rates(self, user):
        request = self.factory.post("/shipping/shipping-rates/", {
            "address_id": self.address.id, "payment_method": "PREPAID",
            "items": [{"product_id": self.product.id, "quantity": 1}],
        }, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return ShippingRateAPIView.as_view()(request)

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_anonymous_request_never_reaches_shiprocket(self, quote):
        self.assertIn(self.rates(None).status_code, (401, 403))
        quote.assert_not_called()

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_other_users_address_is_not_found(self, quote):
        response = self.rates(self.other)
        self.assertEqual(response.status_code, 404)
        quote.assert_not_called()

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_owner_gets_rates(self, quote):
        quote.return_value = {"data": {"available_courier_companies": [
            {"courier_company_id": 7, "courier_name": "C", "freight_charge": 10, "is_surface": True}]}}
        self.assertEqual(self.rates(self.user).status_code, 200)


class LegacyRateEndpointAccessTests(TestCase):
    """order/shipping-rates and shipping/order-courier-rates are access controlled."""

    def setUp(self):
        from django.core.cache import cache
        from order.views import get_shipping_rates
        from shiprocket.views import OrderCourierRatesAPIView
        cache.clear()
        self.legacy_rates = get_shipping_rates
        self.order_rates = OrderCourierRatesAPIView.as_view()
        self.factory = APIRequestFactory()
        self.me = User.objects.create_user(username="lg-me", email="lgme@example.test", password="x-pass-123")
        self.other = User.objects.create_user(username="lg-other", email="lgo@example.test", password="x-pass-123")
        self.address = Address.objects.create(
            user=self.me, full_name="Me", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(name="LG Co", pincode="400001", pickup_location="p")
        self.product = Product.objects.create(
            company=self.company, name="P", price=Decimal("10"), final_price=Decimal("10"), is_active=True,
        )
        self.order = ShipOrder.objects.create(
            order_number="QNXLG", user=self.me, company=self.company, product=self.product,
            address=self.address, quantity=1, payment_method="COD", subtotal=Decimal("10"),
            shipping_charge=Decimal("0"), total_amount=Decimal("10"),
        )

    def legacy(self, user):
        request = self.factory.post("/order/shipping-rates/", {
            "product_ids": [self.product.id], "address_id": self.address.id,
        }, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return self.legacy_rates(request)

    def courier_rates(self, user):
        request = self.factory.post("/shipping/order-courier-rates/", {"order_id": self.order.id}, format="json")
        force_authenticate(request, user=user)
        return self.order_rates(request)

    @patch("order.views.calculate_shipping_rate")
    def test_legacy_rates_need_login(self, calc):
        self.assertIn(self.legacy(None).status_code, (401, 403))
        calc.assert_not_called()

    @patch("order.views.calculate_shipping_rate")
    def test_legacy_rates_reject_someone_elses_address(self, calc):
        self.assertEqual(self.legacy(self.other).status_code, 404)
        calc.assert_not_called()

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_order_courier_rates_forbidden_for_unrelated_user(self, quote):
        self.assertEqual(self.courier_rates(self.other).status_code, 403)
        quote.assert_not_called()

    @patch("shiprocket.views.ShiprocketService.check_serviceability")
    def test_order_courier_rates_allowed_for_buyer(self, quote):
        quote.return_value = {"data": {"available_courier_companies": []}}
        self.assertNotEqual(self.courier_rates(self.me).status_code, 403)

    @patch("order.views.select_recommended_courier")
    @patch("order.views.calculate_shipping_rate")
    def test_legacy_rates_work_after_length_field_fix(self, calc, pick):
        self.product.length = "12"
        self.product.save(update_fields=["length"])
        calc.return_value = {}
        pick.return_value = {"rate": 100, "courier_name": "C", "courier_company_id": 1}

        response = self.legacy(self.me)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(calc.call_args.args[0]["length"], 12)


class ExpireUnpaidCheckoutsTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        self.timedelta, self.timezone = timedelta, timezone
        self.user = User.objects.create_user(username="ex", email="ex@example.test", password="x-pass-123")
        self.address = Address.objects.create(
            user=self.user, full_name="B", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(name="EX Co", pincode="400001", pickup_location="p")
        self.product = Product.objects.create(
            company=self.company, name="P", price=Decimal("10"), final_price=Decimal("10"),
            is_active=True, stock_quantity=8,
        )

    def make(self, number, method="PREPAID", age_minutes=120, reserved=True, **order_kwargs):
        checkout = ShipCheckout.objects.create(
            checkout_number=number, user=self.user, address=self.address, payment_method=method,
            subtotal=Decimal("20"), total_amount=Decimal("20"),
        )
        ShipCheckout.objects.filter(pk=checkout.pk).update(
            created_at=self.timezone.now() - self.timedelta(minutes=age_minutes)
        )
        order = ShipOrder.objects.create(
            order_number=number + "-1", checkout=checkout, user=self.user, company=self.company,
            product=self.product, address=self.address, quantity=2, payment_method=method,
            subtotal=Decimal("20"), total_amount=Decimal("20"), stock_reserved=reserved, **order_kwargs,
        )
        ShipOrderItem.objects.create(order=order, product=self.product, quantity=2, price=Decimal("10"), total=Decimal("20"))
        return checkout, order

    def run_cmd(self, **kw):
        from shiprocket.management.commands.expire_unpaid_checkouts import expire_unpaid_checkouts
        return expire_unpaid_checkouts(60, **kw)

    def test_old_unpaid_prepaid_checkout_is_cancelled_and_stock_returned_once(self):
        _, order = self.make("QNXE1")
        expired, _ = self.run_cmd()
        self.assertEqual(expired, ["QNXE1"])
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, "CANCELLED")
        self.assertFalse(order.stock_reserved)
        self.assertEqual(self.product.stock_quantity, 10)
        self.run_cmd()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 10)

    def test_recent_cod_paid_and_confirmed_checkouts_are_left_alone(self):
        self.make("QNXE2", age_minutes=5)
        self.make("QNXE3", method="COD")
        paid, _ = self.make("QNXE4")
        ShipCheckout.objects.filter(pk=paid.pk).update(payment_status=True)
        self.make("QNXE5", admin_confirmed=True)
        self.assertEqual(self.run_cmd()[0], [])

    def test_checkout_with_a_recorded_payment_is_not_expired(self):
        checkout, order = self.make("QNXE6")
        RazorpayPayment.objects.create(
            order=order, checkout=checkout, razorpay_order_id="order_E6",
            razorpay_payment_id="pay_E6", amount=Decimal("20"), status="created",
        )
        self.assertEqual(self.run_cmd()[0], [])

    def test_dry_run_changes_nothing(self):
        _, order = self.make("QNXE7")
        self.assertEqual(self.run_cmd(dry_run=True)[0], ["QNXE7"])
        order.refresh_from_db()
        self.assertEqual(order.status, "PENDING")
        self.assertTrue(order.stock_reserved)

    def test_cannot_start_payment_for_an_expired_checkout(self):
        from payment.views import CreateRazorpayOrderAPIView
        checkout, _ = self.make("QNXE8")
        self.run_cmd()
        request = APIRequestFactory().post("/payment/razorpay/create-order/", {"checkout_id": checkout.id}, format="json")
        force_authenticate(request, user=self.user)
        self.assertEqual(CreateRazorpayOrderAPIView.as_view()(request).status_code, 409)


class AutoCreateAfterPaymentTests(TestCase):
    """PREPAID orders create their Shiprocket order right after payment (opt-in)."""

    def setUp(self):
        self.buyer = User.objects.create_user(username="au", email="au@example.test", password="x-pass-123")
        address = Address.objects.create(
            user=self.buyer, full_name="Buyer", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        company = Company.objects.create(name="Auto Co", pincode="400001", pickup_location="p")
        product = Product.objects.create(
            company=company, name="P", price=Decimal("10"), final_price=Decimal("10"),
            weight="1", length="10", width="10", height="10", is_active=True,
        )
        self.orders = {}
        for method, paid in (("PREPAID", True), ("COD", False), ("PREPAID-UNPAID", False)):
            real = method.split("-")[0]
            order = ShipOrder.objects.create(
                order_number="QNXAU" + method[:4] + str(paid), user=self.buyer, company=company,
                product=product, address=address, quantity=1, payment_method=real,
                payment_status=paid, subtotal=Decimal("10"), shipping_charge=Decimal("0"),
                total_amount=Decimal("10"), courier_id=7, courier_name="C",
            )
            ShipOrderItem.objects.create(order=order, product=product, quantity=1,
                                         price=Decimal("10"), total=Decimal("10"))
            self.orders[method] = order

    def run_auto(self, *keys):
        from shiprocket.auto_create import auto_create_after_payment
        return auto_create_after_payment([self.orders[k].id for k in keys])

    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_off_by_default(self, create_order):
        self.assertEqual(self.run_auto("PREPAID"), [])
        create_order.assert_not_called()

    @override_settings(SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True)
    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_paid_prepaid_order_gets_a_shiprocket_order_and_is_confirmed(self, create_order):
        create_order.return_value = {"status_code": 1, "order_id": 9, "shipment_id": "SR-AUTO"}
        order = self.orders["PREPAID"]

        self.assertEqual(self.run_auto("PREPAID"), [order.id])

        order.refresh_from_db()
        self.assertTrue(order.admin_confirmed)
        self.assertIsNone(order.admin_confirmed_by)
        self.assertEqual(order.status, "CONFIRMED")
        self.assertEqual(Shipment.objects.get(order=order).shipment_id, "SR-AUTO")

    @override_settings(SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True)
    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_cod_unpaid_and_repeat_calls_never_reach_shiprocket(self, create_order):
        create_order.return_value = {"status_code": 1, "order_id": 9, "shipment_id": "SR-AUTO"}

        self.assertEqual(self.run_auto("COD", "PREPAID-UNPAID"), [])
        create_order.assert_not_called()

        self.run_auto("PREPAID")
        self.assertEqual(self.run_auto("PREPAID"), [])
        self.assertEqual(create_order.call_count, 1)

    @override_settings(SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True)
    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_shiprocket_failure_leaves_order_for_admin_retry(self, create_order):
        create_order.side_effect = RuntimeError("Shiprocket down")
        order = self.orders["PREPAID"]

        self.assertEqual(self.run_auto("PREPAID"), [])

        order.refresh_from_db()
        self.assertFalse(order.admin_confirmed)
        self.assertEqual(order.status, "PENDING")

    @override_settings(SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT=True)
    @patch("shiprocket.views.ShiprocketService.create_order")
    def test_cancelled_order_is_skipped(self, create_order):
        ShipOrder.objects.filter(pk=self.orders["PREPAID"].pk).update(status="CANCELLED")
        self.assertEqual(self.run_auto("PREPAID"), [])
        create_order.assert_not_called()


class ShippingOperationsAccessTests(TestCase):
    """Label/manifest/pickup/manual-delivered and all-orders lists are admin only."""

    ADMIN_VIEWS = (
        "GenerateLabelAPIView", "GenerateManifestAPIView", "DownloadManifestAPIView",
        "PickupRequestAPIView", "CancelPickupAPIView", "ManualOrderDeliveredAPIView",
        "ReturnShiprocketOrderAPIView", "PrepaidCancelledOrderListAPIView",
        "ReturnShiprocketOrderListAPIView", "ShipmentListAPIView",
        "DeliveredProductsListAPIView", "PackingMaterialEnquiryListAPIView",
    )

    def setUp(self):
        import shiprocket.views as views
        self.views = views
        self.factory = APIRequestFactory()
        self.admin = User.objects.create_user(username="so-adm", email="soadm@example.test", password="x-pass-123", is_staff=True)
        self.buyer = User.objects.create_user(username="so-byr", email="sobyr@example.test", password="x-pass-123")
        self.owner = User.objects.create_user(username="so-own", email="soown@example.test", password="x-pass-123")
        self.other = User.objects.create_user(username="so-oth", email="sooth@example.test", password="x-pass-123")
        address = Address.objects.create(
            user=self.buyer, full_name="B", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        company = Company.objects.create(name="SO Co", pincode="400001", pickup_location="p", user=self.owner)
        product = Product.objects.create(company=company, name="P", price=Decimal("10"), final_price=Decimal("10"), is_active=True)
        self.order = ShipOrder.objects.create(
            order_number="QNXSO1", user=self.buyer, company=company, product=product, address=address,
            quantity=1, payment_method="PREPAID", payment_status=True, subtotal=Decimal("10"),
            total_amount=Decimal("10"), status="SHIPPED",
        )
        self.shipment = Shipment.objects.create(order=self.order, shipment_id="SR-TRACK", status="NEW")

    def call(self, view_name, user=None, data=None):
        request = self.factory.post("/shipping/x/", data or {}, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return getattr(self.views, view_name).as_view()(request)

    def test_admin_views_reject_anonymous_and_non_admin(self):
        for name in self.ADMIN_VIEWS:
            self.assertIn(self.call(name).status_code, (401, 403), name)
            self.assertEqual(self.call(name, self.buyer).status_code, 403, name)
            self.assertEqual(self.call(name, self.owner).status_code, 403, name)

    def test_admin_passes_the_gate_on_every_view(self):
        for name in self.ADMIN_VIEWS:
            self.assertNotIn(self.call(name, self.admin).status_code, (401, 403), name)

    def test_anonymous_cannot_mark_an_order_delivered(self):
        response = self.call("ManualOrderDeliveredAPIView", data={"order_id": self.order.id})
        self.assertIn(response.status_code, (401, 403))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "SHIPPED")
        self.assertIsNone(self.order.delivered_date)

    def test_admin_can_mark_an_order_delivered(self):
        response = self.call("ManualOrderDeliveredAPIView", self.admin, {"order_id": self.order.id})
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "DELIVERED")

    @patch("shiprocket.views.ShiprocketService.track_shipment")
    def test_tracking_is_limited_to_buyer_company_owner_and_admin(self, track):
        track.return_value = {"tracking_data": {}}
        data = {"shipment_id": "SR-TRACK"}
        self.assertIn(self.call("TrackShipmentAPIView", data=data).status_code, (401, 403))
        self.assertEqual(self.call("TrackShipmentAPIView", self.other, data).status_code, 403)
        track.assert_not_called()
        for allowed in (self.buyer, self.owner, self.admin):
            self.assertEqual(self.call("TrackShipmentAPIView", allowed, data).status_code, 200)

