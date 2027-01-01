from django.test import TestCase # type: ignore

# Create your tests here.


from rest_framework.test import APIRequestFactory, force_authenticate

from accounts.models import User
from company.models import Company
from product.models import Product
from product.views import (
    ApproveProductAPIView, ApproveProductUpdateAPIView,
    RejectProductAPIView, RejectProductUpdateAPIView,
)


class ProductModerationAccessTests(TestCase):
    """Approving or rejecting products/updates is an admin-only action."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.plain = User.objects.create_user(username="pm", email="pm@example.test", password="x-pass-123")
        self.admin = User.objects.create_user(username="pa", email="pa@example.test", password="x-pass-123", is_staff=True)
        company = Company.objects.create(name="PM Co", pincode="400001", pickup_location="p", user=self.plain)
        self.product = Product.objects.create(company=company, name="P", price=1, final_price=1,
                                              is_active=False, status="pending")

    def call(self, view, user=None):
        request = self.factory.post("/x/", {"product_id": self.product.id, "request_id": 1,
                                            "reject_reason": "no"}, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return view.as_view()(request)

    def test_anonymous_and_non_admin_are_rejected_and_nothing_changes(self):
        for view in (ApproveProductAPIView, RejectProductAPIView,
                     ApproveProductUpdateAPIView, RejectProductUpdateAPIView):
            self.assertIn(self.call(view).status_code, (401, 403), view.__name__)
            self.assertEqual(self.call(view, self.plain).status_code, 403, view.__name__)
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, "pending")
        self.assertFalse(self.product.is_active)

    def test_admin_can_approve(self):
        response = self.call(ApproveProductAPIView, self.admin)
        self.assertNotIn(response.status_code, (401, 403))
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, "approved")

