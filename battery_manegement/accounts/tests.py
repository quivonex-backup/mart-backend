from django.test import TestCase

# Create your tests here.


class PublicRegistrationRoleTests(TestCase):
    """Public sign-up must not be able to create an admin-role account."""

    def setUp(self):
        from admin_profile.models import admin_Role
        self.admin_role = admin_Role.objects.create(role_name="Admin")
        self.user_role = admin_Role.objects.create(role_name="Customer")

    def data(self, role):
        return {"username": "newbie", "email": "newbie@example.test", "password": "x-pass-123", "name": "N", "phone_number": "9000000009", "role": role.id}

    def test_serializer_rejects_admin_role(self):
        from accounts.serializers import UserRegisterSerializer
        serializer = UserRegisterSerializer(data=self.data(self.admin_role))
        self.assertFalse(serializer.is_valid())
        self.assertIn("role", serializer.errors)

    def test_serializer_still_accepts_other_roles(self):
        from accounts.serializers import UserRegisterSerializer
        serializer = UserRegisterSerializer(data=self.data(self.user_role))
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_partner_registration_rejects_admin_role(self):
        from rest_framework.test import APIRequestFactory
        from accounts.models import EmailOTP, User
        from enquiry.models import MarketingPartner
        from enquiry.views import CompleteMarketingPartnerRegistrationAPIView as V
        MarketingPartner.objects.create(full_name="P", email="part@example.test", mobile="9000000008")
        EmailOTP.objects.create(email="part@example.test", otp="123456", is_verified=True)
        factory = APIRequestFactory()
        body = {"email": "part@example.test", "username": "partner1", "password": "x-pass-123"}
        response = V.as_view()(factory.post("/x/", {**body, "role": "Admin"}, format="json"))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="partner1").exists())
        # SQLite matches role names case-sensitively (404), MySQL does not (400); never 201.
        response = V.as_view()(factory.post("/x/", {**body, "role": "admin"}, format="json"))
        self.assertIn(response.status_code, (400, 404))
        self.assertFalse(User.objects.filter(username="partner1").exists())
        response = V.as_view()(factory.post("/x/", {**body, "role": "Customer"}, format="json"))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(User.objects.get(username="partner1").role.role_name, "Customer")

