from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase

from state.services.shiprocket import REQUEST_TIMEOUT, ShiprocketService


class ShiprocketClientTests(TestCase):
    def setUp(self):
        cache.clear()

    @patch("state.services.shiprocket.requests.post")
    def test_login_token_is_cached_and_login_has_timeout(self, post):
        post.return_value = MagicMock(status_code=200, json=lambda: {"token": "tok-1"})

        self.assertEqual(ShiprocketService.get_token(), "tok-1")
        self.assertEqual(ShiprocketService.get_token(), "tok-1")

        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["timeout"], REQUEST_TIMEOUT)

    @patch("state.services.shiprocket.requests.post")
    def test_force_refresh_logs_in_again(self, post):
        post.return_value = MagicMock(status_code=200, json=lambda: {"token": "tok-2"})
        ShiprocketService.get_token()
        ShiprocketService.get_token(force_refresh=True)
        self.assertEqual(post.call_count, 2)

    @patch("state.services.shiprocket.requests.post")
    def test_failed_login_is_not_cached(self, post):
        post.return_value = MagicMock(status_code=401)
        with self.assertRaises(Exception):
            ShiprocketService.get_token()
        post.return_value = MagicMock(status_code=200, json=lambda: {"token": "tok-3"})
        self.assertEqual(ShiprocketService.get_token(), "tok-3")

    @patch("state.services.shiprocket.requests.get")
    @patch("state.services.shiprocket.ShiprocketService.get_headers", return_value={})
    def test_api_calls_send_a_timeout(self, _headers, get):
        get.return_value = MagicMock(json=lambda: {"data": {}})
        ShiprocketService.check_serviceability("400001", "411001", 1, 10, 10, 10)
        self.assertEqual(get.call_args.kwargs["timeout"], REQUEST_TIMEOUT)

    def test_single_create_order_definition(self):
        import inspect
        source = inspect.getsource(ShiprocketService)
        self.assertEqual(source.count("def create_order("), 1)

class MasterDataAccessTests(TestCase):
    """Location master data: writes are admin only, reads stay public."""

    WRITE_VIEWS = ('StateCreateAPIView', 'StateUpdateAPIView', 'StateDeleteAPIView', 'DistrictCreateAPIView', 'DistrictUpdateAPIView', 'DistrictDeleteAPIView', 'TalukaCreateAPIView', 'TalukaUpdateAPIView', 'TalukaDeleteAPIView', 'VillageCreateAPIView', 'VillageDeleteAPIView')

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        self.factory = APIRequestFactory()
        self.force = force_authenticate
        User = get_user_model()
        self.admin = User.objects.create_user(username="st-adm", email="stadm@example.test", password="x-pass-123", is_staff=True)
        self.user = User.objects.create_user(username="st-usr", email="stusr@example.test", password="x-pass-123")

    def call(self, name, user=None, data=None, method="post"):
        import importlib
        view = getattr(importlib.import_module("state.views"), name)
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

    def test_location_dropdown_reads_stay_public(self):
        for name in ("StateListActiveAPIView", "DistrictListActiveAPIView", "TalukaListActiveAPIView"):
            self.assertNotIn(self.call(name, method="get").status_code, (401, 403), name)

