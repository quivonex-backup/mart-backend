from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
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
            weight="1", length="10", width="10", height="10", is_active=True,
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
            {"courier_company_id": 11, "courier_name": "Available Courier", "freight_charge": 12, "is_surface": True}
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
