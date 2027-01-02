from django.test import TestCase

# Create your tests here.


import os
import tempfile

from django.core.management import call_command


class ListPublicEndpointsTests(TestCase):
    def test_report_lists_open_endpoints_and_skips_protected_ones(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "report.md")
            call_command("list_public_endpoints", output=path, stdout=open(os.devnull, "w"))
            report = open(path, encoding="utf-8").read()
        self.assertIn("/payment/razorpay/webhook/", report)          # open on purpose (signed)
        self.assertNotIn("/payment/razorpay/refund/", report)        # admin only


class HealthAndScalingConfigTests(TestCase):
    """Load-balancer health checks and the scaling configuration."""

    def test_liveness_is_public_and_needs_no_login(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_readiness_reports_database_and_cache(self):
        response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["checks"], {"database": "ok", "cache": "ok"})

    def test_readiness_returns_503_when_the_database_is_down(self):
        from unittest.mock import patch
        with patch("core.health.connection.cursor", side_effect=Exception("db down")):
            response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["checks"]["database"], "unavailable")

    def test_readiness_returns_503_when_the_cache_is_down(self):
        from unittest.mock import patch
        with patch("core.health.cache.set", side_effect=Exception("redis down")):
            response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["checks"]["cache"], "unavailable")

    def test_gunicorn_config_loads_with_sane_defaults(self):
        import runpy
        from pathlib import Path
        conf = runpy.run_path(str(Path(__file__).resolve().parent.parent / "gunicorn.conf.py"))
        self.assertEqual(conf["worker_class"], "gthread")
        self.assertGreaterEqual(conf["workers"], 1)
        self.assertGreaterEqual(conf["threads"], 2)
        self.assertGreaterEqual(conf["timeout"], 60)  # AI image generation is synchronous

    def test_real_settings_keep_connections_alive_and_bound_redis_waits(self):
        # Import the project's own settings (the test settings replace the DB with SQLite).
        import importlib
        real = importlib.import_module("battery_manegement.settings")
        db = real.DATABASES["default"]
        self.assertTrue(db["CONN_HEALTH_CHECKS"])
        self.assertIn("connect_timeout", db["OPTIONS"])
        redis_options = real.CACHES["default"]["OPTIONS"]
        self.assertGreater(redis_options["SOCKET_TIMEOUT"], 0)
        self.assertGreater(redis_options["SOCKET_CONNECT_TIMEOUT"], 0)
        self.assertFalse(redis_options["IGNORE_EXCEPTIONS"])  # off unless explicitly enabled
        self.assertTrue(real.STATIC_ROOT)
