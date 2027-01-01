from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory

from accounts.models import User
from agreement.models import AgreementProduct, CompanyAgreement
from commission.models import CompanyWallet, PlatformWallet
from commission.views import ShiprocketDeliveryWebhookAPIView
from company.models import Company
from order.models import Address
from product.models import Product
from shiprocket.models import ShipOrder, ShipOrderItem


WEBHOOK_TOKEN = "test-webhook-token"


@override_settings(SHIPROCKET_WEBHOOK_TOKEN=WEBHOOK_TOKEN)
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
            HTTP_X_API_KEY=WEBHOOK_TOKEN,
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


class CommissionReversalTests(TestCase):
    def setUp(self):
        from commission.models import PlatformWalletTransaction, WalletTransaction
        self.WalletTransaction, self.PlatformWalletTransaction = WalletTransaction, PlatformWalletTransaction
        buyer = User.objects.create_user(username="rv", email="rv@example.test", password="x-pass-123")
        address = Address.objects.create(
            user=buyer, full_name="B", mobile_no="9000000000", address_line1="1 St",
            city="Pune", state="MH", district="Pune", taluka="Haveli", village="Pune", pincode="411001",
        )
        self.company = Company.objects.create(name="RV Co", pincode="400001", pickup_location="p")
        product = Product.objects.create(company=self.company, name="P", price=Decimal("100"),
                                         final_price=Decimal("100"), is_active=True)
        self.order = ShipOrder.objects.create(
            order_number="QNXRV1", user=buyer, company=self.company, product=product, address=address,
            quantity=1, payment_method="PREPAID", payment_status=True, status="RETURNED",
            subtotal=Decimal("100"), total_amount=Decimal("100"),
        )
        self.company_wallet = CompanyWallet.objects.create(company=self.company, balance=Decimal("500.00"))
        self.platform_wallet = PlatformWallet.objects.create(balance=Decimal("40.00"))
        WalletTransaction.objects.create(wallet=self.company_wallet, order=self.order, product=product,
                                         transaction_type="CREDIT", amount=Decimal("90.00"),
                                         commission_percentage=Decimal("10.00"), sale_amount=Decimal("100.00"))
        PlatformWalletTransaction.objects.create(wallet=self.platform_wallet, order=self.order, product=product,
                                                 transaction_type="CREDIT", amount=Decimal("10.00"),
                                                 commission_percentage=Decimal("10.00"), sale_amount=Decimal("100.00"))

    def test_reversal_debits_exactly_what_was_credited_and_only_once(self):
        from commission.services import reverse_commission_for_order

        first = reverse_commission_for_order(self.order)
        second = reverse_commission_for_order(self.order)

        self.company_wallet.refresh_from_db()
        self.platform_wallet.refresh_from_db()
        self.assertEqual(first["company"], Decimal("90.00"))
        self.assertEqual(first["platform"], Decimal("10.00"))
        self.assertEqual(second["company"] + second["platform"], Decimal("0.00"))
        self.assertEqual(self.company_wallet.balance, Decimal("410.00"))
        self.assertEqual(self.platform_wallet.balance, Decimal("30.00"))
        self.assertEqual(self.WalletTransaction.objects.filter(order=self.order, transaction_type="DEBIT").count(), 1)

    def test_order_that_was_never_credited_changes_nothing(self):
        from commission.services import reverse_commission_for_order
        self.WalletTransaction.objects.all().delete()
        self.PlatformWalletTransaction.objects.all().delete()

        result = reverse_commission_for_order(self.order)

        self.company_wallet.refresh_from_db()
        self.assertEqual(sum(result.values()), Decimal("0.00"))
        self.assertEqual(self.company_wallet.balance, Decimal("500.00"))

    def test_balance_may_go_negative_when_already_paid_out(self):
        from commission.services import reverse_commission_for_order
        CompanyWallet.objects.filter(pk=self.company_wallet.pk).update(balance=Decimal("20.00"))

        reverse_commission_for_order(self.order)

        self.company_wallet.refresh_from_db()
        self.assertEqual(self.company_wallet.balance, Decimal("-70.00"))


@override_settings(SHIPROCKET_WEBHOOK_TOKEN=WEBHOOK_TOKEN)
class DeliveryWebhookAccessTests(TestCase):
    def setUp(self):
        from rest_framework.test import force_authenticate
        self.force_authenticate = force_authenticate
        self.factory = APIRequestFactory()

    def call(self, user=None, token=None):
        extra = {"HTTP_X_API_KEY": token} if token is not None else {}
        request = self.factory.post("/commission/shiprocket/delivery-webhook/",
                                    {"order_number": "NOPE"}, format="json", **extra)
        if user is not None:
            self.force_authenticate(request, user=user)
        return ShiprocketDeliveryWebhookAPIView.as_view()(request)

    def test_anonymous_and_wrong_token_are_rejected(self):
        self.assertEqual(self.call().status_code, 401)
        self.assertEqual(self.call(token="wrong").status_code, 401)

    @override_settings(SHIPROCKET_WEBHOOK_TOKEN="")
    def test_empty_configured_token_never_matches(self):
        self.assertEqual(self.call(token="").status_code, 401)

    def test_non_admin_user_is_forbidden(self):
        user = User.objects.create_user(username="plain", email="p@example.test", password="x-pass-123")
        self.assertEqual(self.call(user=user).status_code, 403)

    def test_valid_token_or_admin_gets_through_to_processing(self):
        admin = User.objects.create_user(username="adm2", email="a2@example.test", password="x-pass-123", is_staff=True)
        self.assertEqual(self.call(token=WEBHOOK_TOKEN).status_code, 404)  # order not found = past the gate
        self.assertEqual(self.call(user=admin).status_code, 404)

