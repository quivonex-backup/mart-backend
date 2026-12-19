import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class ServiceType(models.TextChoices):
    GENERAL = "general", "General"
    MART = "mart", "QNX Mart"
    REMART = "remart", "QNX ReMart"
    REALESTATE = "realestate", "Real Estate"


class AIConversation(models.Model):
    """
    One chat thread owned by one authenticated user.
    Holds the rolling summary so we never send full history to the LLM.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_conversations")
    title = models.CharField(max_length=255, blank=True)

    # Last service the user was talking about (helps follow-ups like "show cheaper ones")
    active_service = models.CharField(max_length=20, choices=ServiceType.choices, default=ServiceType.GENERAL)

    # Last extracted filters, e.g. {"city": "Pune", "bhk": 2, "max_budget": 8000000}
    context_state = models.JSONField(default=dict, blank=True)

    # ---- Memory ----
    summary = models.TextField(blank=True)
    last_summarized_message = models.ForeignKey(
        "AIMessage", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    message_count = models.PositiveIntegerField(default=0)

    # ---- State ----
    is_archived = models.BooleanField(default=False)
    is_deleted = models.BooleanField(default=False)  # soft delete, keeps data for analytics

    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_conversations"
        ordering = ["-last_message_at", "-created_at"]
        indexes = [
            models.Index(fields=["user", "is_deleted", "-last_message_at"]),
        ]

    def __str__(self):
        return f"{self.user} - {self.title or 'New chat'}"


class AIMessage(models.Model):
    """
    A single message in a conversation (user or assistant).
    `cards` go to the frontend; `ref_map` stays on the server and is never
    sent to the LLM or exposed through the API.
    """

    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"

    class Status(models.TextChoices):
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"

    class Feedback(models.IntegerChoices):
        DISLIKE = -1, "Dislike"
        LIKE = 1, "Like"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()

    # ---- Intent (filled on user messages) ----
    service = models.CharField(max_length=20, choices=ServiceType.choices, default=ServiceType.GENERAL)
    intent_data = models.JSONField(default=dict, blank=True)

    # ---- Results (filled on assistant messages) ----
    # Frontend cards: [{"ref": "P1", "type": "product", "slug": "...", "title": "...", "price": "...", "image": "..."}]
    cards = models.JSONField(default=list, blank=True)
    # Server only: {"P1": {"model": "product", "pk": 12}}
    ref_map = models.JSONField(default=dict, blank=True)

    # ---- Observability ----
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SUCCESS)
    error_message = models.TextField(blank=True)
    llm_model = models.CharField(max_length=100, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)

    feedback = models.SmallIntegerField(choices=Feedback.choices, null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ai_messages"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["conversation", "created_at"]),
        ]

    def __str__(self):
        return f"{self.role}: {self.content[:40]}"


class AIChatSettings(models.Model):
    """
    Single-row settings editable from admin (same pattern as BazaarSettings),
    so memory/limits can be tuned without a redeploy.
    """

    is_enabled = models.BooleanField(default=True)

    # Memory tuning
    history_window = models.PositiveIntegerField(default=6)        # recent messages sent raw to LLM
    summary_threshold = models.PositiveIntegerField(default=10)    # unsummarized msgs before re-summarizing

    # Limits
    max_results_per_query = models.PositiveIntegerField(default=5)
    max_message_length = models.PositiveIntegerField(default=1000)
    daily_message_limit = models.PositiveIntegerField(default=100)  # per user

    # Which services the bot may answer about
    mart_enabled = models.BooleanField(default=True)
    remart_enabled = models.BooleanField(default=True)
    realestate_enabled = models.BooleanField(default=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_chat_settings"
        verbose_name = "AI Chat Settings"
        verbose_name_plural = "AI Chat Settings"

    def __str__(self):
        return "AI Chat Settings"

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj











#=======================================================================================
#=======================================================================================

from django.conf import settings
from django.db import models
from django.db.models import Q, F
from django.utils import timezone


class AIImageGenerationPlan(models.Model):
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    credits = models.PositiveIntegerField()
    duration_days = models.PositiveIntegerField(default=30)
    daily_image_limit = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    weekly_image_limit = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["price", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(price__gte=0), name="ai_img_plan_price_nonnegative"),
            models.CheckConstraint(condition=Q(credits__gt=0), name="ai_img_plan_credits_positive"),
            models.CheckConstraint(condition=Q(duration_days__gt=0), name="ai_img_plan_duration_positive"),
        ]

    def __str__(self):
        return self.name


class AIImageGenerationOrder(models.Model):
    STATUS_PENDING = "PENDING"
    STATUS_PAID = "PAID"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_PAID, "Paid"),
        (STATUS_FAILED, "Failed"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ai_image_generation_orders",
    )
    plan = models.ForeignKey(
        AIImageGenerationPlan,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    # Snapshot plan details so later plan edits do not change an existing order.
    plan_name = models.CharField(max_length=120)
    credits = models.PositiveIntegerField()
    duration_days = models.PositiveIntegerField()
    daily_image_limit = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    weekly_image_limit = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    razorpay_order_id = models.CharField(max_length=100, unique=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True, null=True, unique=True)
    razorpay_signature = models.CharField(max_length=255, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    paid_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["razorpay_order_id"]),
        ]

    def __str__(self):
        return f"AI image order {self.pk} - {self.user_id}"


class AIImageGenerationSubscription(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ai_image_generation_subscriptions",
    )
    plan = models.ForeignKey(
        AIImageGenerationPlan,
        on_delete=models.PROTECT,
        related_name="subscriptions",
    )
    order = models.OneToOneField(
        AIImageGenerationOrder,
        on_delete=models.PROTECT,
        related_name="subscription",
    )
    total_credits = models.PositiveIntegerField()
    used_credits = models.PositiveIntegerField(default=0)
    remaining_credits = models.PositiveIntegerField()
    reserved_credits = models.PositiveIntegerField(default=0)
    daily_image_limit = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    weekly_image_limit = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    start_date = models.DateTimeField()
    end_date = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_active", "end_date"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(used_credits__lte=F("total_credits")), name="ai_img_used_lte_total"),
            models.CheckConstraint(condition=Q(remaining_credits__lte=F("total_credits")), name="ai_img_remaining_lte_total"),
        ]

    def __str__(self):
        return f"{self.user_id} - {self.plan.name}"

    @property
    def days_remaining(self):
        if not self.is_active or self.end_date <= timezone.now():
            return 0
        seconds = (self.end_date - timezone.now()).total_seconds()
        return max(0, int((seconds + 86399) // 86400))

    @property
    def is_valid(self):
        return self.is_active and self.start_date <= timezone.now() < self.end_date


class AIImageGenerationRequest(models.Model):
    STATUS_PENDING = "PENDING"
    STATUS_PROCESSING = "PROCESSING"
    STATUS_COMPLETED = "COMPLETED"
    STATUS_PARTIAL = "PARTIAL"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_PROCESSING, "Processing"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_PARTIAL, "Partially completed"),
        (STATUS_FAILED, "Failed"),
    ]

    STYLE_STUDIO = "STUDIO"
    STYLE_LIFESTYLE = "LIFESTYLE"
    STYLE_ADVERTISING = "ADVERTISING"
    STYLE_CLOSEUP = "CLOSEUP"
    STYLE_CUSTOM = "CUSTOM"
    STYLE_CHOICES = [
        (STYLE_STUDIO, "Studio"),
        (STYLE_LIFESTYLE, "Lifestyle"),
        (STYLE_ADVERTISING, "Advertising"),
        (STYLE_CLOSEUP, "Close-up"),
        (STYLE_CUSTOM, "Custom"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ai_image_generation_requests",
    )
    subscription = models.ForeignKey(
        AIImageGenerationSubscription,
        on_delete=models.PROTECT,
        related_name="generation_requests",
    )
    input_image_key = models.CharField(max_length=1024, blank=True)
    input_image_mime_type = models.CharField(max_length=100, blank=True, default="image/jpeg")
    product_name = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    custom_prompt = models.TextField(blank=True)
    image_style = models.CharField(max_length=20, choices=STYLE_CHOICES, default=STYLE_STUDIO)
    requested_images = models.PositiveSmallIntegerField()
    successful_images = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "created_at"]),
            models.Index(fields=["subscription", "created_at"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(requested_images__gt=0), name="ai_img_request_count_positive"),
        ]

    def __str__(self):
        return f"Image generation {self.pk} - {self.user_id}"


class AIImageGenerationImage(models.Model):
    generation = models.ForeignKey(
        AIImageGenerationRequest,
        on_delete=models.CASCADE,
        related_name="generated_images",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ai_image_generation_images",
    )
    image_key = models.CharField(max_length=1024)
    image_url = models.URLField(max_length=2048, blank=True)
    image_index = models.PositiveSmallIntegerField()
    is_selected = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["image_index", "id"]
        constraints = [
            models.UniqueConstraint(fields=["generation", "image_index"], name="uniq_ai_img_generation_index"),
        ]

    def __str__(self):
        return f"Generated image {self.pk}"


class AIImageGenerationCreditTransaction(models.Model):
    TYPE_CREDIT = "CREDIT"
    TYPE_RESERVE = "RESERVE"
    TYPE_DEBIT = "DEBIT"
    TYPE_REFUND = "REFUND"
    TYPE_CHOICES = [
        (TYPE_CREDIT, "Credit"),
        (TYPE_RESERVE, "Reserve"),
        (TYPE_DEBIT, "Debit"),
        (TYPE_REFUND, "Refund"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ai_image_generation_credit_transactions",
    )
    subscription = models.ForeignKey(
        AIImageGenerationSubscription,
        on_delete=models.PROTECT,
        related_name="credit_transactions",
    )
    generation = models.ForeignKey(
        AIImageGenerationRequest,
        on_delete=models.PROTECT,
        related_name="credit_transactions",
        blank=True,
        null=True,
    )
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    credits = models.PositiveIntegerField()
    balance_after = models.PositiveIntegerField()
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"]),
            models.Index(fields=["subscription", "created_at"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(credits__gt=0), name="ai_img_credit_tx_positive"),
        ]

    def __str__(self):
        return f"{self.transaction_type} {self.credits} credits - user {self.user_id}"
