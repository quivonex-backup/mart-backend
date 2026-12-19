# AI Image Generation API (Synchronous / No Celery)

## Included
- `serializers.py`
- `views.py`
- `urls.py`
- `image_generation/gemini_service.py`
- `image_generation/prompt_service.py`
- `image_generation/s3_service.py`
- `image_generation/image_service.py`

This version runs Gemini image generation directly inside the `generate/` API request.
It does **not** import Celery, enqueue tasks, or require a Redis/RabbitMQ broker.

## Required model fields
These files assume the six AI image-generation models previously supplied are already present in `ai/models.py` and migrated. `AIImageGenerationRequest` must include:

```python
input_image_mime_type = models.CharField(max_length=100, blank=True, default="image/jpeg")
```

If this field is missing from your model, add it and run migrations.

## Folder placement

```text
ai/
├── models.py
├── serializers.py
├── views.py
├── urls.py
└── image_generation/
    ├── __init__.py
    ├── gemini_service.py
    ├── prompt_service.py
    ├── s3_service.py
    └── image_service.py
```

Do not put these service files under an `ai/services/` directory.

## Dependencies

```bash
pip install razorpay google-genai boto3
```

No Celery, Redis, or RabbitMQ dependency is required for this feature.

## Settings

```python
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL")
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")
```

The existing AWS S3 settings in your project are used by `s3_service.py`.

## URL inclusion

In the project's root `urls.py`:

```python
path("api/ai/", include("ai.urls")),
```

## Authentication policy
- Plan list: public (`AllowAny`).
- Plan create/update/deactivate: Django staff/admin users (`IsAdminUser`, requires `is_staff=True`).
- Purchase, subscription, credits and image operations: authenticated users (`IsAuthenticated`).

If your admin accounts are identified by a custom `role` instead of `is_staff`, replace `IsAdminUser` with your project's existing admin-role permission class.

## API request notes
- Create plan: JSON `name`, `description`, `price`, `credits`, `duration_days`.
- Update plan: JSON `plan_id` plus fields to update.
- Create order: JSON `plan_id`.
- Verify payment: JSON `razorpay_order_id`, `razorpay_payment_id`, `razorpay_signature`.
- Generate: multipart form-data fields `product_name`, `description`, `custom_prompt`, `image_style`, `requested_images`, optional `image`.
- Status: JSON `generation_id`.
- Select: JSON `generation_id`, `image_ids` (array).
- Delete: JSON `image_id`.

All endpoints use POST.

## Synchronous generation behavior
The `generate/` endpoint does not return immediately with `202 Accepted`. It waits for Gemini to generate the requested images, uploads successful images to S3, finalizes credit usage/refunds, and then returns the final generation record.

- Full success: HTTP `200`.
- Partial success: HTTP `200`, with the generation status set to `PARTIAL`; credits for failed images are refunded.
- All images fail: HTTP `502`, with the generation status set to `FAILED`; reserved credits are refunded.

The status and history endpoints remain available so the frontend can retrieve the saved generation record and image details.

## Important deployment notes
1. Verify the exact Gemini image model identifier enabled for your Google AI Studio project. This service reads `GEMINI_IMAGE_MODEL`. A text-only model such as `gemini-3-flash-preview` is not necessarily an image-generation model.
2. Synchronous generation can take a long time, especially when multiple images are requested. Configure suitable timeouts for the frontend/client, Nginx, and Gunicorn. A client timeout does not necessarily mean the server stopped generating; check the generation status/history before retrying to avoid duplicate generation and charges.
3. Use private S3 objects and presigned URLs. URLs returned by the serializer expire after one hour.
4. A new successful subscription purchase deactivates previous active subscriptions and does not roll unused credits forward.
5. Plan-management APIs remain restricted to staff/admin accounts.
