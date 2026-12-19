import logging
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Case, F, Q, Sum, When
from django.utils import timezone

from ..models import (
    AIImageGenerationCreditTransaction,
    AIImageGenerationImage,
    AIImageGenerationRequest,
    AIImageGenerationSubscription,
)
from .prompt_service import build_image_prompt
from .s3_service import (
    build_image_key,
    delete_object,
    extension_from_mime_type,
    get_object_bytes,
    get_image_url,
    upload_bytes,
)

logger = logging.getLogger(__name__)


class ImageGenerationServiceError(Exception):
    pass


class ImageGenerationQuotaError(ImageGenerationServiceError):
    def __init__(self, message, quota):
        super().__init__(message)
        self.quota = quota


def get_generation_quota(subscription, now, exclude_generation_id=None):
    daily_limit = subscription.daily_image_limit if subscription else None
    weekly_limit = subscription.weekly_image_limit if subscription else None
    quota = {
        "daily_image_limit": daily_limit,
        "weekly_image_limit": weekly_limit,
        "daily_remaining": None,
        "weekly_remaining": None,
        "daily_resets_at": None,
        "weekly_resets_at": None,
        "max_images_now": min(subscription.remaining_credits, 8) if subscription else 0,
    }
    if daily_limit is None and weekly_limit is None:
        return quota

    tz = timezone.get_default_timezone()
    today = timezone.localtime(now, tz).date()
    monday = today - timedelta(days=today.weekday())
    day_start = datetime.combine(today, time.min, tzinfo=tz)
    day_end = datetime.combine(today + timedelta(days=1), time.min, tzinfo=tz)
    week_start = datetime.combine(monday, time.min, tzinfo=tz)
    week_end = datetime.combine(monday + timedelta(days=7), time.min, tzinfo=tz)
    images = Case(
        When(
            status__in=(
                AIImageGenerationRequest.STATUS_PENDING,
                AIImageGenerationRequest.STATUS_PROCESSING,
            ),
            then=F("requested_images"),
        ),
        default=F("successful_images"),
    )
    generations = AIImageGenerationRequest.objects.filter(
        user_id=subscription.user_id,
        created_at__gte=week_start if weekly_limit is not None else day_start,
        created_at__lt=week_end if weekly_limit is not None else day_end,
    )
    if exclude_generation_id is not None:
        generations = generations.exclude(pk=exclude_generation_id)
    counts = generations.aggregate(
        daily=Sum(images, filter=Q(created_at__gte=day_start, created_at__lt=day_end)),
        weekly=Sum(images),
    )
    for period, limit, reset_at in (
        ("daily", daily_limit, day_end),
        ("weekly", weekly_limit, week_end),
    ):
        if limit is None:
            continue
        remaining = max(0, limit - (counts[period] or 0))
        quota[f"{period}_remaining"] = remaining
        quota[f"{period}_resets_at"] = reset_at
        quota["max_images_now"] = min(quota["max_images_now"], remaining)
    return quota


def generate_image(prompt, input_image_bytes=None, input_mime_type="image/jpeg"):
    provider = getattr(settings, "AI_IMAGE_PROVIDER", "gemini").strip().lower()
    if provider == "cloudflare":
        from .cloudflare_service import generate_image as provider_generate
    elif provider == "gemini":
        from .gemini_service import generate_image as provider_generate
    else:
        raise ImageGenerationServiceError("Invalid AI image provider configuration.")

    return provider_generate(
        prompt=prompt,
        input_image_bytes=input_image_bytes,
        input_mime_type=input_mime_type,
    )


def reserve_generation_credits(generation):
    with transaction.atomic():
        locked_generation = (
            AIImageGenerationRequest.objects
            .select_for_update()
            .get(pk=generation.pk)
        )
        if locked_generation.status != AIImageGenerationRequest.STATUS_PENDING:
            raise ImageGenerationServiceError("Generation request is not pending.")

        subscription = (
            AIImageGenerationSubscription.objects
            .select_for_update()
            .get(pk=locked_generation.subscription_id, user_id=locked_generation.user_id)
        )

        now = timezone.now()
        if not subscription.is_active or not (subscription.start_date <= now < subscription.end_date):
            raise ImageGenerationServiceError("Your subscription is expired or inactive.")

        if subscription.remaining_credits < locked_generation.requested_images:
            raise ImageGenerationServiceError("Insufficient image-generation credits.")

        quota = get_generation_quota(
            subscription, locked_generation.created_at,
            exclude_generation_id=locked_generation.pk,
        )
        for period in ("daily", "weekly"):
            remaining = quota[f"{period}_remaining"]
            if remaining is not None and locked_generation.requested_images > remaining:
                raise ImageGenerationQuotaError(
                    f"Only {remaining} image(s) remain in your {period} allowance.",
                    quota,
                )

        subscription.remaining_credits -= locked_generation.requested_images
        subscription.reserved_credits += locked_generation.requested_images
        subscription.save(update_fields=[
            "remaining_credits", "reserved_credits", "updated_at"
        ])

        AIImageGenerationCreditTransaction.objects.create(
            user=locked_generation.user,
            subscription=subscription,
            generation=locked_generation,
            transaction_type=AIImageGenerationCreditTransaction.TYPE_RESERVE,
            credits=locked_generation.requested_images,
            balance_after=subscription.remaining_credits,
            description=f"Reserved credits for generation #{locked_generation.pk}.",
        )


def _finalize_credits(generation_id, successful_count, error_message=""):
    with transaction.atomic():
        locked_generation = (
            AIImageGenerationRequest.objects
            .select_for_update()
            .get(pk=generation_id)
        )

        if locked_generation.status in (
            AIImageGenerationRequest.STATUS_COMPLETED,
            AIImageGenerationRequest.STATUS_PARTIAL,
            AIImageGenerationRequest.STATUS_FAILED,
        ):
            return

        subscription = (
            AIImageGenerationSubscription.objects
            .select_for_update()
            .get(pk=locked_generation.subscription_id, user_id=locked_generation.user_id)
        )

        requested = locked_generation.requested_images
        failed_count = requested - successful_count

        subscription.reserved_credits = max(0, subscription.reserved_credits - requested)
        subscription.used_credits += successful_count

        # The reserved credits were already removed from remaining_credits.
        # Record the successful debit at that balance, then restore failed
        # image credits and record the refund at the restored balance.
        debit_balance_after = subscription.remaining_credits
        subscription.remaining_credits += failed_count
        refund_balance_after = subscription.remaining_credits

        subscription.save(update_fields=[
            "reserved_credits", "used_credits", "remaining_credits", "updated_at"
        ])

        if successful_count:
            AIImageGenerationCreditTransaction.objects.create(
                user=locked_generation.user,
                subscription=subscription,
                generation=locked_generation,
                transaction_type=AIImageGenerationCreditTransaction.TYPE_DEBIT,
                credits=successful_count,
                balance_after=debit_balance_after,
                description=f"Used credits for generation #{locked_generation.pk}.",
            )

        if failed_count:
            AIImageGenerationCreditTransaction.objects.create(
                user=locked_generation.user,
                subscription=subscription,
                generation=locked_generation,
                transaction_type=AIImageGenerationCreditTransaction.TYPE_REFUND,
                credits=failed_count,
                balance_after=refund_balance_after,
                description=f"Refunded {failed_count} failed image(s) for generation #{locked_generation.pk}.",
            )

        locked_generation.successful_images = successful_count
        locked_generation.completed_at = timezone.now()
        locked_generation.error_message = error_message[:4000]

        if successful_count == requested:
            locked_generation.status = AIImageGenerationRequest.STATUS_COMPLETED
        elif successful_count:
            locked_generation.status = AIImageGenerationRequest.STATUS_PARTIAL
        else:
            locked_generation.status = AIImageGenerationRequest.STATUS_FAILED

        locked_generation.save(update_fields=[
            "successful_images", "completed_at", "error_message",
            "status", "updated_at",
        ])


def release_reserved_credits(generation_id, reason):
    """Release all reserved credits if a generation could not be queued."""
    with transaction.atomic():
        generation = (
            AIImageGenerationRequest.objects
            .select_for_update()
            .get(pk=generation_id)
        )
        if generation.status != AIImageGenerationRequest.STATUS_PENDING:
            return

        subscription = (
            AIImageGenerationSubscription.objects
            .select_for_update()
            .get(pk=generation.subscription_id, user_id=generation.user_id)
        )
        amount = generation.requested_images
        subscription.reserved_credits = max(0, subscription.reserved_credits - amount)
        subscription.remaining_credits += amount
        subscription.save(update_fields=[
            "reserved_credits", "remaining_credits", "updated_at"
        ])

        AIImageGenerationCreditTransaction.objects.create(
            user=generation.user,
            subscription=subscription,
            generation=generation,
            transaction_type=AIImageGenerationCreditTransaction.TYPE_REFUND,
            credits=amount,
            balance_after=subscription.remaining_credits,
            description=f"Released reserved credits: {reason}"[:255],
        )
        generation.status = AIImageGenerationRequest.STATUS_FAILED
        generation.error_message = reason[:4000]
        generation.completed_at = timezone.now()
        generation.save(update_fields=[
            "status", "error_message", "completed_at", "updated_at"
        ])


def process_generation(generation_id):
    with transaction.atomic():
        generation = (
            AIImageGenerationRequest.objects
            .select_for_update()
            .select_related("user", "subscription")
            .get(pk=generation_id)
        )
        if generation.status != AIImageGenerationRequest.STATUS_PENDING:
            return generation
        generation.status = AIImageGenerationRequest.STATUS_PROCESSING
        generation.save(update_fields=["status", "updated_at"])

    input_image_bytes = None
    if generation.input_image_key:
        try:
            input_image_bytes = get_object_bytes(generation.input_image_key)
        except Exception as exc:
            logger.exception("Unable to retrieve input image for generation %s", generation_id)
            _finalize_credits(generation_id, 0, str(exc))
            return AIImageGenerationRequest.objects.get(pk=generation_id)

    successes = 0
    errors = []

    for index in range(1, generation.requested_images + 1):
        key = None
        try:
            prompt = build_image_prompt(generation, variation_number=index)
            result = generate_image(
                prompt=prompt,
                input_image_bytes=input_image_bytes,
                input_mime_type=generation.input_image_mime_type or "image/jpeg",
            )
            mime_type = result["mime_type"]
            key = build_image_key(
                generation.user_id,
                generation.pk,
                extension_from_mime_type(mime_type),
            )
            upload_bytes(result["data"], key, mime_type)
            AIImageGenerationImage.objects.create(
                generation=generation,
                user=generation.user,
                image_key=key,
                image_index=index,
            )
            successes += 1
        except Exception as exc:
            logger.exception("Image %s failed for generation %s", index, generation_id)
            errors.append(f"Image {index}: {str(exc)}")
            if key:
                try:
                    delete_object(key)
                except Exception:
                    logger.exception("Unable to clean up generated S3 image %s", key)

    _finalize_credits(generation_id, successes, "; ".join(errors))
    return AIImageGenerationRequest.objects.get(pk=generation_id)


def delete_generated_image(image):
    delete_object(image.image_key)
    image.is_active = False
    image.save(update_fields=["is_active"])
    return image


def generated_image_url(image, expires_in=3600):
    return get_image_url(image.image_key, expires_in=expires_in)
