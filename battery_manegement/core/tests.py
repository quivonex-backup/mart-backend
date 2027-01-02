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

