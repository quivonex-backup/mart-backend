from django.test import TestCase

# Create your tests here.

from unittest.mock import patch

from rest_framework.test import APIRequestFactory, force_authenticate

from accounts.models import User
from AI.views import (
    AIImageGenerationCleanupExecuteAPIView,
    AIImageGenerationCleanupPreviewAPIView,
)


class ImageCleanupAccessTests(TestCase):
    """Image cleanup deletes S3 images; only admins may call it."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin = User.objects.create_user(username="cl-adm", email="cladm@example.test", password="x-pass-123", is_staff=True)
        self.user = User.objects.create_user(username="cl-usr", email="clusr@example.test", password="x-pass-123")

    def call(self, view, user=None, data=None):
        request = self.factory.post("/ai/image-generation/admin/cleanup/", data or {}, format="json")
        if user is not None:
            force_authenticate(request, user=user)
        return view.as_view()(request)

    @patch("AI.views.delete_object")
    def test_execute_rejects_anonymous_and_non_admin_without_deleting(self, delete_object):
        view = AIImageGenerationCleanupExecuteAPIView
        self.assertIn(self.call(view, data={"confirm": True}).status_code, (401, 403))
        self.assertEqual(self.call(view, self.user, {"confirm": True}).status_code, 403)
        delete_object.assert_not_called()

    def test_preview_rejects_anonymous_and_non_admin(self):
        view = AIImageGenerationCleanupPreviewAPIView
        self.assertIn(self.call(view).status_code, (401, 403))
        self.assertEqual(self.call(view, self.user).status_code, 403)

    def test_admin_passes_the_gate(self):
        # Past the permission check: the views answer for themselves (e.g. 400 without confirm=true).
        response = self.call(AIImageGenerationCleanupExecuteAPIView, self.admin, {})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(self.call(AIImageGenerationCleanupPreviewAPIView, self.admin).status_code, (401, 403))

