from django.test import TestCase

# Create your tests here.


class PartnerDataAccessTests(TestCase):
    """Bank details and partner wallet/commission are for the partner or an admin."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from commission.models import MarketingPartnerWallet
        from enquiry.models import BankDetails, MarketingPartner

        self.factory = APIRequestFactory()
        self.force = force_authenticate
        User = get_user_model()
        self.admin = User.objects.create_user(username="pa-adm", email="paadm@example.test", password="x-pass-123", is_staff=True)
        self.owner = User.objects.create_user(username="pa-own", email="paown@example.test", password="x-pass-123")
        self.stranger = User.objects.create_user(username="pa-str", email="pastr@example.test", password="x-pass-123")
        self.partner = MarketingPartner.objects.create(user=self.owner, full_name="P", email="p@example.test", mobile="9000000001")
        MarketingPartnerWallet.objects.create(marketing_partner=self.partner)
        self.bank = BankDetails.objects.create(
            marketing_partner=self.partner, account_holder_name="P", bank_name="B",
            account_number="123456", ifsc_code="IFSC0000001",
        )
        self.other_partner = MarketingPartner.objects.create(full_name="Q", email="q@example.test", mobile="9000000002")

    def call(self, view, user, data):
        request = self.factory.post("/x/", data, format="json")
        if user is not None:
            self.force(request, user=user)
        return view.as_view()(request)

    def test_retrieve_bank_details(self):
        from enquiry.views import RetrieveBankDetailsAPIView as V
        data = {"marketing_partner": self.partner.id}
        self.assertIn(self.call(V, None, data).status_code, (401, 403))
        self.assertEqual(self.call(V, self.stranger, data).status_code, 403)
        self.assertEqual(self.call(V, self.owner, data).status_code, 200)
        self.assertEqual(self.call(V, self.admin, data).status_code, 200)

    def test_update_bank_details(self):
        from enquiry.views import UpdateBankDetailsAPIView as V
        data = {"id": self.bank.id, "bank_name": "Evil"}
        self.assertIn(self.call(V, None, data).status_code, (401, 403))
        self.assertEqual(self.call(V, self.stranger, data).status_code, 403)
        self.bank.refresh_from_db()
        self.assertEqual(self.bank.bank_name, "B")
        self.assertEqual(self.call(V, self.owner, {"id": self.bank.id, "bank_name": "New"}).status_code, 200)
        self.bank.refresh_from_db()
        self.assertEqual(self.bank.bank_name, "New")

    def test_update_cannot_move_bank_details_to_another_partner(self):
        from enquiry.views import UpdateBankDetailsAPIView as V
        self.call(V, self.owner, {"id": self.bank.id, "marketing_partner": self.other_partner.id})
        self.bank.refresh_from_db()
        self.assertEqual(self.bank.marketing_partner_id, self.partner.id)

    def test_create_bank_details_only_for_own_partner(self):
        from enquiry.views import CreateBankDetailsAPIView as V
        data = {"marketing_partner": self.other_partner.id, "account_holder_name": "Q", "bank_name": "B",
                "account_number": "999", "ifsc_code": "IFSC0000002"}
        self.assertIn(self.call(V, None, data).status_code, (401, 403))
        self.assertEqual(self.call(V, self.owner, data).status_code, 403)
        self.assertEqual(self.call(V, self.admin, data).status_code, 201)

    def test_partner_wallet_and_order_commission(self):
        from commission.views import MarketingPartnerWalletDetailsAPIView as W, MarketingPartnerOrderCommissionAPIView as C
        wdata = {"marketing_partner_id": self.partner.id}
        self.assertIn(self.call(W, None, wdata).status_code, (401, 403))
        self.assertEqual(self.call(W, self.stranger, wdata).status_code, 403)
        self.assertEqual(self.call(W, self.owner, wdata).status_code, 200)
        self.assertEqual(self.call(W, self.admin, wdata).status_code, 200)
        cdata = {"marketing_partner_id": self.partner.id, "order_number": "NOPE"}
        self.assertIn(self.call(C, None, cdata).status_code, (401, 403))
        self.assertEqual(self.call(C, self.stranger, cdata).status_code, 403)
        self.assertEqual(self.call(C, self.owner, cdata).status_code, 404)


class EnquiryAndAgreementAccessTests(TestCase):
    """Enquiry/partner lists and counts, and the agreement list/download."""

    ADMIN_ENQUIRY_VIEWS = (
        "ApprovedMarketingPartnerCountAPIView", "ApprovedMarketingPartnerListAPIView",
        "CompanyProductEnquiryListAPIView", "EnquirycountListAPIView", "ApprovedEnquiryList",
        "EnquiryListAPIView", "LatestEnquiryListAPIView", "LatestUEnquiryListAPIView",
        "MarketingHeadListAPIView", "MarketingPartnerListAPIView", "ProductEnquiryCompleteCountAPIView",
        "ProductEnquiryDeliveredListAllAPIView", "ProductEnquiryDeliveredListAPIView",
        "CompletedProductEnquiryAllListAPIView", "ProductEnquiryDispatchedRetrieveAllAPIView",
        "ProductEnquiryCountAPIView", "UenquiryListAPIView",
    )

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from company.models import Company
        from enquiry.models import MarketingPartner

        self.factory = APIRequestFactory()
        self.force = force_authenticate
        User = get_user_model()
        self.admin = User.objects.create_user(username="ea-adm", email="eaadm@example.test", password="x-pass-123", is_staff=True)
        self.owner = User.objects.create_user(username="ea-own", email="eaown@example.test", password="x-pass-123")
        self.stranger = User.objects.create_user(username="ea-str", email="eastr@example.test", password="x-pass-123")
        self.company = Company.objects.create(name="EA Co", pincode="400001", pickup_location="p", user=self.owner)
        self.partner = MarketingPartner.objects.create(
            user=self.owner, full_name="P", email="ep@example.test", mobile="9000000003",
            application_type="marketing_partner",
        )

    def call(self, module, view, user, data=None):
        import importlib
        request = self.factory.post("/x/", data or {}, format="json")
        if user is not None:
            self.force(request, user=user)
        return getattr(importlib.import_module(module), view).as_view()(request)

    def test_all_record_enquiry_views_are_admin_only(self):
        for name in self.ADMIN_ENQUIRY_VIEWS:
            self.assertIn(self.call("enquiry.views", name, None).status_code, (401, 403), name)
            self.assertEqual(self.call("enquiry.views", name, self.stranger).status_code, 403, name)
            self.assertEqual(self.call("enquiry.views", name, self.owner).status_code, 403, name)
            self.assertNotIn(self.call("enquiry.views", name, self.admin).status_code, (401, 403), name)

    def test_company_wise_counts_are_limited_to_the_company_owner(self):
        for name in ("CompanyWiseEnquiryCountAPIView", "CompanyWiseProductEnquiryCountAPIView"):
            data = {"company_id": self.company.id}
            self.assertIn(self.call("enquiry.views", name, None, data).status_code, (401, 403), name)
            self.assertEqual(self.call("enquiry.views", name, self.stranger, data).status_code, 403, name)
            self.assertEqual(self.call("enquiry.views", name, self.owner, data).status_code, 200, name)
            self.assertEqual(self.call("enquiry.views", name, self.admin, data).status_code, 200, name)

    def test_partner_scoped_lists_are_limited_to_that_partner(self):
        data = {"partner_id": self.partner.id}
        name = "PartnerCompaniesByIdAPIView"
        self.assertIn(self.call("enquiry.views", name, None, data).status_code, (401, 403))
        self.assertEqual(self.call("enquiry.views", name, self.stranger, data).status_code, 403)
        self.assertEqual(self.call("enquiry.views", name, self.owner, data).status_code, 200)

    def test_agreement_lists_admin_only_and_downloads_owner_or_admin(self):
        for name in ("CompanyAgreementListAPIView", "MarketingPartnerAgreementListAPIView"):
            self.assertIn(self.call("agreement.views", name, None).status_code, (401, 403), name)
            self.assertEqual(self.call("agreement.views", name, self.owner).status_code, 403, name)
            self.assertNotIn(self.call("agreement.views", name, self.admin).status_code, (401, 403), name)
        for name in ("CompanyAgreementDownloadAPIView", "MarketingPartnerAgreementDownloadAPIView"):
            data = {"agreement_id": 999999}
            self.assertIn(self.call("agreement.views", name, None, data).status_code, (401, 403), name)
            self.assertEqual(self.call("agreement.views", name, self.owner, data).status_code, 404, name)

    def test_approval_and_agreement_actions_are_admin_only(self):
        views = (
            ("enquiry.views", "EnquiryApproveRejectAPIView"), ("enquiry.views", "RejectMarketingPartnerAPIView"),
            ("enquiry.views", "SendToCompanyAPIView"),
            ("agreement.views", "CompanyAgreementCreateAPIView"), ("agreement.views", "CompanyAgreementStatusAPIView"),
            ("agreement.views", "CompanyAgreementTerminateAPIView"),
            ("agreement.views", "MarketingPartnerAgreementCreateAPIView"),
            ("agreement.views", "MarketingPartnerAgreementStatusAPIView"),
            ("agreement.views", "MarketingPartnerAgreementTerminateAPIView"),
        )
        for module, name in views:
            self.assertIn(self.call(module, name, None).status_code, (401, 403), name)
            self.assertEqual(self.call(module, name, self.stranger).status_code, 403, name)
            self.assertEqual(self.call(module, name, self.owner).status_code, 403, name)
            self.assertNotIn(self.call(module, name, self.admin).status_code, (401, 403), name)

