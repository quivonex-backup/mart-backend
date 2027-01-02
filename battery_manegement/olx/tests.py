from django.test import TestCase

# Create your tests here.

class MarketplaceConfigAccessTests(TestCase):
    """Marketplace configuration: writes are admin only, reads stay public."""

    WRITE_VIEWS = ('BazaarAttributeCreateAPIView', 'BazaarCommunicationPlanCreateAPIView', 'BazaarCommunicationPlanUpdateAPIView', 'BazaarCommunicationSettingsUpdateAPIView', 'BazaarCategoryCreateAPIView', 'BazaarPlanCreateAPIView', 'BazaarPricingCreateAPIView', 'BazaarSettingsCreateAPIView', 'BazaarSettingsUpdateAPIView', 'BazaarSubCategoryCreateAPIView', 'BazaarSubCategoryDeleteAPIView')

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        self.factory = APIRequestFactory()
        self.force = force_authenticate
        User = get_user_model()
        self.admin = User.objects.create_user(username="ox-adm", email="oxadm@example.test", password="x-pass-123", is_staff=True)
        self.user = User.objects.create_user(username="ox-usr", email="oxusr@example.test", password="x-pass-123")

    def call(self, name, user=None, data=None, method="post"):
        import importlib
        view = getattr(importlib.import_module("olx.views"), name)
        request = getattr(self.factory, method)("/x/", data or {}, format="json")
        if user is not None:
            self.force(request, user=user)
        return view.as_view()(request)

    def test_changes_need_an_admin(self):
        for name in self.WRITE_VIEWS:
            for method in ("post", "put", "delete"):
                self.assertIn(self.call(name, None, method=method).status_code, (401, 403, 405), name)
                self.assertIn(self.call(name, self.user, method=method).status_code, (403, 405), name)
            self.assertNotIn(self.call(name, self.admin).status_code, (401, 403), name)

    def test_reads_stay_public_and_own_enquiries_need_login(self):
        self.assertNotIn(self.call("BazaarPlanListAPIView", method="get").status_code, (401, 403))
        self.assertNotIn(self.call("BazaarCategoryListAPIView", method="get").status_code, (401, 403))
        self.assertEqual(self.call("BazaarEnquiryListAPIView").status_code, 401)
        self.assertEqual(self.call("BazaarEnquiryListAPIView", self.user).status_code, 200)

