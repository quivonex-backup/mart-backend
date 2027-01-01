from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from admin_profile.models import UserAdmin, admin_Role

PREVIEW_URL = "/AI/image-generation/admin/cleanup/preview/"  # an admin-only endpoint


class AdminLoginAccountTests(TestCase):
    """Admin tokens must be issued for the accounts.User the admin acts as."""

    def setUp(self):
        self.admin_role = admin_Role.objects.create(role_name="Admin", description="x")
        self.support_role = admin_Role.objects.create(role_name="Support", description="x")
        self.client = APIClient()

    def make_admin(self, username="boss", email="boss@example.test", role=None):
        admin = UserAdmin(username=username, name="Boss", email=email, phone_number="1",
                          role=role or self.admin_role)
        admin.set_password("pw-12345!", save=False)
        admin.save()
        return admin

    def login(self, username="boss"):
        return self.client.post("/admin_profile/admin/login/",
                                {"username": username, "password": "pw-12345!"}, format="json")

    def call_admin_endpoint(self, access):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer " + access)
        return client.post(PREVIEW_URL, {}, format="json")

    def test_token_belongs_to_the_admins_own_account_not_a_same_id_customer(self):
        # A plain customer whose id equals the UserAdmin id (the old bug).
        customer = User.objects.create_user(username="cust", email="cust@example.test",
                                            password="x-pass-123", id=1)
        admin = self.make_admin()
        self.assertEqual(admin.id, customer.id)

        response = self.login()

        self.assertEqual(response.status_code, 200)
        account_id = response.data["user"]["account_user_id"]
        self.assertNotEqual(account_id, customer.id)
        self.assertEqual(response.data["user"]["id"], admin.id)
        account = User.objects.get(pk=account_id)
        self.assertTrue(account.is_staff)
        self.assertFalse(account.has_usable_password())
        self.assertIn(self.call_admin_endpoint(response.data["token"]["access"]).status_code, (200, 400))

    def test_login_reuses_the_same_account(self):
        self.make_admin()
        first = self.login().data["user"]["account_user_id"]
        second = self.login().data["user"]["account_user_id"]
        self.assertEqual(first, second)
        self.assertEqual(User.objects.count(), 1)

    def test_non_admin_role_gets_a_non_staff_account(self):
        self.make_admin(username="helper", email="helper@example.test", role=self.support_role)
        response = self.login("helper")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.get(pk=response.data["user"]["account_user_id"]).is_staff)
        self.assertEqual(self.call_admin_endpoint(response.data["token"]["access"]).status_code, 403)

    def test_email_clash_with_a_customer_is_refused_without_a_token(self):
        User.objects.create_user(username="cust", email="boss@example.test", password="x-pass-123")
        self.make_admin()
        response = self.login()
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("token", response.data)

    def test_existing_admin_account_with_same_email_is_linked_not_duplicated(self):
        existing = User.objects.create_user(username="owner", email="boss@example.test",
                                            password="x-pass-123", is_staff=True)
        old_hash = existing.password
        self.make_admin()
        response = self.login()
        self.assertEqual(response.data["user"]["account_user_id"], existing.id)
        existing.refresh_from_db()
        self.assertEqual(existing.password, old_hash)
        self.assertEqual(User.objects.count(), 1)

    def test_wrong_password_still_fails(self):
        self.make_admin()
        response = self.client.post("/admin_profile/admin/login/",
                                    {"username": "boss", "password": "nope"}, format="json")
        self.assertEqual(response.status_code, 400)


class AdminCreateAccessTests(TestCase):
    def setUp(self):
        self.role = admin_Role.objects.create(role_name="Admin", description="x")
        self.payload = {"username": "new", "password": "pw-12345!", "name": "N",
                        "email": "new@example.test", "phone_number": "1", "role": self.role.id}

    def post(self, user=None, data=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user=user)
        return client.post("/admin_profile/admin/create/", data or self.payload, format="json")

    def test_anonymous_and_non_admin_cannot_create_admins(self):
        plain = User.objects.create_user(username="p", email="p@example.test", password="x-pass-123")
        self.assertIn(self.post().status_code, (401, 403))
        self.assertEqual(self.post(plain).status_code, 403)
        self.assertEqual(UserAdmin.objects.count(), 0)

    def test_admin_creates_an_admin_with_a_ready_account(self):
        boss = User.objects.create_user(username="b", email="b@example.test", password="x-pass-123", is_staff=True)
        response = self.post(boss)
        self.assertEqual(response.status_code, 201)
        created = UserAdmin.objects.get(username="new")
        self.assertIsNotNone(created.account_id)
        self.assertTrue(created.account.is_staff)

    def test_email_clash_rolls_back_the_new_admin(self):
        boss = User.objects.create_user(username="b", email="b@example.test", password="x-pass-123", is_staff=True)
        User.objects.create_user(username="c", email="new@example.test", password="x-pass-123")
        self.assertEqual(self.post(boss).status_code, 409)
        self.assertEqual(UserAdmin.objects.count(), 0)


class UserListAccessTests(TestCase):
    """The two user-list endpoints expose every user's email and phone."""

    URLS = ("/admin_profile/admins/", "/accounts/users/")

    def setUp(self):
        self.plain = User.objects.create_user(username="pl", email="pl@example.test", password="x-pass-123")
        self.boss = User.objects.create_user(username="bs", email="bs@example.test", password="x-pass-123", is_staff=True)

    def post(self, url, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user=user)
        return client.post(url, {}, format="json")

    def test_anonymous_and_non_admin_get_nothing(self):
        for url in self.URLS:
            anonymous = self.post(url)
            self.assertIn(anonymous.status_code, (401, 403), url)
            self.assertNotIn("pl@example.test", str(anonymous.data), url)
            forbidden = self.post(url, self.plain)
            self.assertEqual(forbidden.status_code, 403, url)
            self.assertNotIn("bs@example.test", str(forbidden.data), url)

    def test_admin_sees_the_users(self):
        for url in self.URLS:
            response = self.post(url, self.boss)
            self.assertEqual(response.status_code, 200, url)
            self.assertIn("pl@example.test", str(response.data), url)

