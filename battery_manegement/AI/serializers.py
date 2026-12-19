from rest_framework import serializers

from .models import AIConversation, AIMessage, AIChatSettings

from .image_generation.s3_service import get_image_url as build_image_url


class AIChatSerializer(serializers.Serializer):
    conversation_id = serializers.UUIDField(
        required=False,
        allow_null=True,
    )

    message = serializers.CharField(
        required=True,
        trim_whitespace=True,
    )


class AIConversationSerializer(serializers.ModelSerializer):

    class Meta:
        model = AIConversation
        fields = [
            "id",
            "title",
            "active_service",
            "context_state",
            "message_count",
            "is_archived",
            "last_message_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "context_state",
            "message_count",
            "last_message_at",
            "created_at",
            "updated_at",
        ]


class AIMessageSerializer(serializers.ModelSerializer):

    class Meta:
        model = AIMessage
        fields = [
            "id",
            "role",
            "content",
            "service",
            "intent_data",
            "cards",
            "status",
            "llm_model",
            "prompt_tokens",
            "completion_tokens",
            "latency_ms",
            "feedback",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "role",
            "service",
            "intent_data",
            "cards",
            "status",
            "llm_model",
            "prompt_tokens",
            "completion_tokens",
            "latency_ms",
            "created_at",
        ]


class AIFeedbackSerializer(serializers.Serializer):

    feedback = serializers.ChoiceField(
        choices=[
            AIMessage.Feedback.LIKE,
            AIMessage.Feedback.DISLIKE,
        ]
    )


class AIConversationUpdateSerializer(serializers.Serializer):

    title = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
    )

    is_archived = serializers.BooleanField(
        required=False,
    )



# ============================================================
# ADMIN SERIALIZERS
# ============================================================

class AIAdminSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIChatSettings
        fields = [
            "is_enabled",
            "history_window",
            "summary_threshold",
            "max_results_per_query",
            "max_message_length",
            "daily_message_limit",
            "mart_enabled",
            "remart_enabled",
            "realestate_enabled",
            "updated_at",
        ]
        read_only_fields = [
            "updated_at",
        ]


class AIAdminUserSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.CharField()


class AIAdminConversationSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    class Meta:
        model = AIConversation
        fields = [
            "id",
            "user",
            "title",
            "active_service",
            "message_count",
            "is_archived",
            "is_deleted",
            "last_message_at",
            "created_at",
            "updated_at",
        ]

    def get_user(self, obj):
        return {
            "id": obj.user.id,
            "name": getattr(obj.user, "name", ""),
            "email": getattr(obj.user, "email", ""),
        }


class AIAdminMessageSerializer(serializers.ModelSerializer):
    conversation_id = serializers.UUIDField(
        source="conversation.id",
        read_only=True
    )

    class Meta:
        model = AIMessage
        fields = [
            "id",
            "conversation_id",
            "role",
            "content",
            "service",
            "intent_data",
            "cards",
            "ref_map",
            "status",
            "error_message",
            "llm_model",
            "prompt_tokens",
            "completion_tokens",
            "latency_ms",
            "feedback",
            "created_at",
        ]

















#==============================================

from rest_framework import serializers

from .models import (
    AIImageGenerationPlan,
    AIImageGenerationOrder,
    AIImageGenerationSubscription,
    AIImageGenerationRequest,
    AIImageGenerationImage,
)

class AIImageGenerationPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIImageGenerationPlan
        fields = [
            "id", "name", "description", "price", "credits",
            "duration_days", "is_active", "created_at", "updated_at",
            "daily_image_limit", "weekly_image_limit",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Plan name is required.")
        queryset = AIImageGenerationPlan.objects.filter(name__iexact=value)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError("A plan with this name already exists.")
        return value

    def validate_price(self, value):
        if value < 0:
            raise serializers.ValidationError("Price cannot be negative.")
        return value

    def validate_credits(self, value):
        if value <= 0:
            raise serializers.ValidationError("Credits must be greater than zero.")
        return value

    def validate_duration_days(self, value):
        if value <= 0:
            raise serializers.ValidationError("Duration must be greater than zero.")
        return value

class AIImageGenerationOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIImageGenerationOrder
        fields = [
            "id", "plan", "plan_name", "credits", "duration_days",
            "daily_image_limit", "weekly_image_limit",
            "amount", "currency", "razorpay_order_id",
            "razorpay_payment_id", "status", "paid_at", "created_at",
        ]
        read_only_fields = fields

class AIImageGenerationSubscriptionSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(source="plan.name", read_only=True)
    days_remaining = serializers.IntegerField(read_only=True)
    is_valid = serializers.BooleanField(read_only=True)

    class Meta:
        model = AIImageGenerationSubscription
        fields = [
            "id", "plan", "plan_name", "order", "total_credits",
            "used_credits", "remaining_credits", "reserved_credits",
            "daily_image_limit", "weekly_image_limit",
            "start_date", "end_date", "days_remaining", "is_valid",
            "is_active", "created_at", "updated_at",
        ]
        read_only_fields = fields

class AIImageGenerationImageSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = AIImageGenerationImage
        fields = [
            "id",
            "generation",
            "image_url",
            "image_index",
            "is_selected",
            "is_active",
            "created_at",
        ]
        read_only_fields = fields

    def get_image_url(self, obj):
        return build_image_url(obj.image_key)

class AIImageGenerationRequestSerializer(serializers.ModelSerializer):
    images = serializers.SerializerMethodField()

    class Meta:
        model = AIImageGenerationRequest
        fields = [
            "id", "product_name", "description",
            "custom_prompt", "image_style", "requested_images",
            "successful_images", "status", "error_message",
            "created_at", "completed_at", "images",
        ]
        read_only_fields = fields

    def get_images(self, obj):
        # History only returns images that have not been deleted/deactivated.
        prefetched_images = getattr(obj, "active_generated_images", None)
        if prefetched_images is None:
            prefetched_images = obj.generated_images.filter(
                is_active=True
            ).order_by("image_index")

        return AIImageGenerationImageSerializer(
            prefetched_images,
            many=True,
            context=self.context,
        ).data

class AIImageGenerationCreateSerializer(serializers.Serializer):
    product_name = serializers.CharField(
        required=False, allow_blank=True, max_length=255
    )
    description = serializers.CharField(required=False, allow_blank=True)
    custom_prompt = serializers.CharField(required=False, allow_blank=True)
    image_style = serializers.ChoiceField(
        choices=AIImageGenerationRequest.STYLE_CHOICES,
        default=AIImageGenerationRequest.STYLE_STUDIO,
    )
    requested_images = serializers.IntegerField(min_value=1, max_value=8, default=4)
    image = serializers.ImageField(required=False, allow_empty_file=False)

    def validate(self, attrs):
        product_name = (attrs.get("product_name") or "").strip()
        description = (attrs.get("description") or "").strip()
        custom_prompt = (attrs.get("custom_prompt") or "").strip()
        image = attrs.get("image")
        style = attrs.get("image_style")

        if not image and not (product_name or description):
            raise serializers.ValidationError(
                "Provide a product image, product name or description."
            )

        if style == AIImageGenerationRequest.STYLE_CUSTOM and not custom_prompt:
            raise serializers.ValidationError(
                "custom_prompt is required when image_style is CUSTOM."
            )

        if image:
            allowed_types = {"image/jpeg", "image/png", "image/webp"}
            if image.content_type not in allowed_types:
                raise serializers.ValidationError(
                    {"image": "Only JPEG, PNG and WEBP images are supported."}
                )
            if image.size > 10 * 1024 * 1024:
                raise serializers.ValidationError(
                    {"image": "Image size cannot exceed 10 MB."}
                )

        attrs["product_name"] = product_name
        attrs["description"] = description
        attrs["custom_prompt"] = custom_prompt
        return attrs
