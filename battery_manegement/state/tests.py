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
