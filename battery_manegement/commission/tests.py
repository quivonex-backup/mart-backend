from datetime import date
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from accounts.models import User
from agreement.models import AgreementProduct, CompanyAgreement
from commission.models import CompanyWallet, PlatformWallet
from commission.views import ShiprocketDeliveryWebhookAPIView
from company.models import Company
from order.models import Address
from product.models import Product
from shiprocket.models import ShipOrder, ShipOrderItem


class DeliveryCommissionTests(TestCase):
    """Commission must cover every item of a company child order."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="buyer", email="buyer@example.test", password="test-pass-123"
        )
        self.address = Address.objects.create(
            user=self.user, full_name="Test Buyer", mobile_no="9000000000",
            address_line1="1 Test Street", city="Pune", state="Maharashtra",
            district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(
            name="Test Batteries", pincode="400001", pickup_location="pickup-a"
        )
        self.agreement = CompanyAgreement.objects.create(
            agreement_number="AG-1", company=self.company,
            agreement_start_date=date(2026, 1, 1), agreement_end_date=date(2027, 1, 1),
            company_owner_name="Owner", company_address="Addr",
        )
        self.p1 = self.make_product("Battery 1", "100.00", "10.00")
        self.p2 = self.make_product("Battery 2", "50.00", "20.00")
        self.factory = APIRequestFactory()

    def make_product(self, name, price, percent):
        product = Product.objects.create(
            company=self.company, name=name, price=Decimal(price),
            final_price=Decimal(price), is_active=True,
        )
        AgreementProduct.objects.create(
            agreement=self.agreement, product=product,
            profit_percentage=Decimal(percent),
        )
        return product

    def make_order(self, number, quantity=1, product=None):
        return ShipOrder.objects.create(
            order_number=number, user=self.user, company=self.company,
            product=product or self.p1, address=self.address, quantity=quantity,
            payment_method="COD", subtotal=Decimal("0"), shipping_charge=Decimal("0"),
            total_amount=Decimal("0"), status="DELIVERED",
        )

    def deliver(self, order_number):
        request = self.factory.post(
            "/commission/shiprocket/delivery-webhook/",
            {"order_number": order_number}, format="json",
        )
        return ShiprocketDeliveryWebhookAPIView.as_view()(request)

    def test_multi_item_order_credits_all_items_once(self):
        order = self.make_order("QNXMULTI", quantity=2)
        for product, qty, price in ((self.p1, 2, "100.00"), (self.p2, 1, "50.00")):
            ShipOrderItem.objects.create(
                order=order, product=product, quantity=qty,
                price=Decimal(price), total=Decimal(price) * qty,
            )

        response = self.deliver("QNXMULTI")

        # sale 250 = 2x100 + 1x50; gross 20 + 10 = 30 (10% and 20%).
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["sale_amount"], "250.00")
        self.assertEqual(response.data["qnx_mart_gross_commission"], "30.00")
        self.assertEqual(response.data["company_amount"], "220.00")
        self.assertEqual(CompanyWallet.objects.get(company=self.company).balance, Decimal("220.00"))
        self.assertEqual(PlatformWallet.objects.get(id=1).balance, Decimal("30.00"))

        again = self.deliver("QNXMULTI")
        self.assertTrue(again.data["commission_already_credited"])
        self.assertEqual(CompanyWallet.objects.get(company=self.company).balance, Decimal("220.00"))

    def test_legacy_order_without_items_uses_order_product(self):
        self.make_order("QNXLEGACY", quantity=2)

        response = self.deliver("QNXLEGACY")

        self.assertEqual(response.data["sale_amount"], "200.00")
        self.assertEqual(response.data["company_amount"], "180.00")
        self.assertEqual(CompanyWallet.objects.get(company=self.company).balance, Decimal("180.00"))

    def test_item_without_agreement_pays_company_in_full(self):
        plain = Product.objects.create(
            company=self.company, name="No agreement", price=Decimal("40.00"),
            final_price=Decimal("40.00"), is_active=True,
        )
        order = self.make_order("QNXPLAIN")
        ShipOrderItem.objects.create(order=order, product=self.p1, quantity=1,
                                     price=Decimal("100.00"), total=Decimal("100.00"))
        ShipOrderItem.objects.create(order=order, product=plain, quantity=1,
                                     price=Decimal("40.00"), total=Decimal("40.00"))

        response = self.deliver("QNXPLAIN")

        self.assertEqual(response.data["qnx_mart_gross_commission"], "10.00")
        self.assertEqual(response.data["company_amount"], "130.00")
