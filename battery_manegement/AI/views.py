from pathlib import Path
from tempfile import NamedTemporaryFile

from django.db.models import Count, Sum, Avg
from django.db.models.functions import TruncDate
from django.db.models import Count
from django.utils import timezone

from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication
from AI.permissions import IsPlatformAdmin

from .ai_engine import PropertyExtractor
from .ai_engine.exceptions import ExtractionError

from .models import (
    AIConversation,
    AIMessage,
    AIChatSettings,
)

from .serializers import (
    AIChatSerializer,
    AIConversationSerializer,
    AIMessageSerializer,
    AIFeedbackSerializer,
    AIConversationUpdateSerializer,

    AIAdminSettingsSerializer,
    AIAdminConversationSerializer,
    AIAdminMessageSerializer,
)

from .services.chat import ChatService
from .throttles import AIChatThrottle









class PropertyPDFExtractionAPIView(APIView):
    """
    Extract real-estate property information and images
    from an uploaded PDF.
    """

    parser_classes = [
        MultiPartParser,
        FormParser,
    ]

    def post(self, request):
        pdf_file = request.FILES.get("file")

        # -----------------------------------------------------
        # Validate file
        # -----------------------------------------------------

        if not pdf_file:
            return Response(
                {
                    "success": False,
                    "message": "PDF file is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # -----------------------------------------------------
        # Validate extension
        # -----------------------------------------------------

        extension = Path(
            pdf_file.name
        ).suffix.lower()

        if extension != ".pdf":
            return Response(
                {
                    "success": False,
                    "message": "Only PDF files are allowed.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        temporary_file_path = None

        try:
            # -------------------------------------------------
            # Save uploaded PDF temporarily
            # -------------------------------------------------

            with NamedTemporaryFile(
                suffix=".pdf",
                delete=False,
            ) as temporary_file:
                for chunk in pdf_file.chunks():
                    temporary_file.write(chunk)
                temporary_file_path = (
                    temporary_file.name
                )

            # -------------------------------------------------
            # Run AI extraction
            # -------------------------------------------------

            extractor = PropertyExtractor()
            result = extractor.extract(
                pdf_path=temporary_file_path,
            )

            # -------------------------------------------------
            # Return response
            # -------------------------------------------------

            return Response(
                result,
                status=status.HTTP_200_OK,
            )

        except ExtractionError as exc:
            return Response(
                {
                    "success": False,
                    "message": str(exc),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        except Exception as exc:
            return Response(
                {
                    "success": False,
                    "message": (
                        "An unexpected error occurred."
                    ),
                    "error": str(exc),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        finally:
            # -------------------------------------------------
            # Delete temporary PDF
            # -------------------------------------------------

            if temporary_file_path:
                temporary_path = Path(
                    temporary_file_path
                )
                if temporary_path.exists():
                    temporary_path.unlink()


class AIChatAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    throttle_classes = [AIChatThrottle]

    def post(self, request):
        serializer = AIChatSerializer(
            data=request.data
        )
        serializer.is_valid(
            raise_exception=True
        )
        message = serializer.validated_data[
            "message"
        ]
        conversation_id = serializer.validated_data.get(
            "conversation_id"
        )
        settings_obj = AIChatSettings.get_solo()

        if not settings_obj.is_enabled:
            return Response(
                {
                    "success": False,
                    "message": (
                        "AI assistant is currently disabled."
                    ),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # -----------------------------------------
        # Daily message limit
        # -----------------------------------------

        today = timezone.localdate()
        daily_count = AIMessage.objects.filter(
            conversation__user=request.user,
            role=AIMessage.Role.USER,
            created_at__date=today,
        ).count()

        if daily_count >= settings_obj.daily_message_limit:
            return Response(
                {
                    "success": False,
                    "message": (
                        "You have reached today's AI "
                        "message limit."
                    ),
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # -----------------------------------------
        # Chat service
        # -----------------------------------------

        try:
            result = ChatService().chat(
                user=request.user,
                message=message,
                conversation_id=conversation_id,
            )
        except ValueError as exc:
            return Response(
                {
                    "success": False,
                    "message": str(exc),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as exc:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Unable to process your request "
                        "right now."
                    ),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        conversation = result["conversation"]
        user_message = result["user_message"]
        assistant_message = result["assistant_message"]

        return Response(
            {
                "success": True,
                "conversation": {
                    "id": str(conversation.id),
                    "title": conversation.title,
                    "active_service": (
                        conversation.active_service
                    ),
                },
                "user_message": {
                    "id": str(user_message.id),
                    "content": user_message.content,
                },
                "assistant_message": {
                    "id": str(assistant_message.id),
                    "content": (
                        assistant_message.content
                    ),
                    "service": (
                        assistant_message.service
                    ),
                    "cards": (
                        assistant_message.cards
                    ),
                    "created_at": (
                        assistant_message.created_at
                    ),
                },
            },
            status=status.HTTP_200_OK,
        )


class AIConversationListCreateAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        conversations = (
            AIConversation.objects
            .filter(
                user=request.user,
                is_deleted=False,
            )
            .order_by(
                "-last_message_at",
                "-created_at",
            )
        )
        serializer = AIConversationSerializer(
            conversations,
            many=True,
        )
        return Response(
            {
                "success": True,
                "count": conversations.count(),
                "results": serializer.data,
            }
        )

    def post(self, request):
        conversation = (
            AIConversation.objects.create(
                user=request.user,
                title=request.data.get(
                    "title",
                    "",
                ),
            )
        )
        serializer = AIConversationSerializer(
            conversation
        )
        return Response(
            {
                "success": True,
                "conversation": serializer.data,
            },
            status=status.HTTP_201_CREATED,
        )


class AIConversationDetailAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_object(
        self,
        request,
        conversation_id,
    ):
        return (
            AIConversation.objects
            .filter(
                id=conversation_id,
                user=request.user,
                is_deleted=False,
            )
            .first()
        )

    def get(
        self,
        request,
        conversation_id,
    ):
        conversation = self.get_object(
            request,
            conversation_id,
        )
        if not conversation:
            return Response(
                {
                    "success": False,
                    "message": "Conversation not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        messages = (
            conversation.messages
            .order_by("created_at")
        )
        return Response(
            {
                "success": True,
                "conversation": {
                    "id": str(conversation.id),
                    "title": conversation.title,
                    "active_service": (
                        conversation.active_service
                    ),
                    "context_state": (
                        conversation.context_state
                    ),
                    "message_count": (
                        conversation.message_count
                    ),
                    "is_archived": (
                        conversation.is_archived
                    ),
                    "created_at": (
                        conversation.created_at
                    ),
                    "updated_at": (
                        conversation.updated_at
                    ),
                },
                "messages": AIMessageSerializer(
                    messages,
                    many=True,
                ).data,
            }
        )

    def patch(
        self,
        request,
        conversation_id,
    ):
        conversation = self.get_object(
            request,
            conversation_id,
        )
        if not conversation:
            return Response(
                {
                    "success": False,
                    "message": "Conversation not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = AIConversationUpdateSerializer(
            data=request.data
        )
        serializer.is_valid(
            raise_exception=True
        )
        validated = serializer.validated_data
        if "title" in validated:
            conversation.title = validated["title"]
        if "is_archived" in validated:
            conversation.is_archived = validated[
                "is_archived"
            ]
        conversation.save()
        return Response(
            {
                "success": True,
                "conversation": AIConversationSerializer(
                    conversation
                ).data,
            }
        )

    def delete(
        self,
        request,
        conversation_id,
    ):
        conversation = self.get_object(
            request,
            conversation_id,
        )
        if not conversation:
            return Response(
                {
                    "success": False,
                    "message": "Conversation not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        conversation.is_deleted = True
        conversation.save(
            update_fields=[
                "is_deleted",
                "updated_at",
            ]
        )
        return Response(
            {
                "success": True,
                "message": "Conversation deleted.",
            },
            status=status.HTTP_200_OK,
        )


class AIMessageFeedbackAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(
        self,
        request,
        message_id,
    ):
        serializer = AIFeedbackSerializer(
            data=request.data
        )
        serializer.is_valid(
            raise_exception=True
        )
        feedback = serializer.validated_data[
            "feedback"
        ]
        message = (
            AIMessage.objects
            .filter(
                id=message_id,
                conversation__user=request.user,
                role=AIMessage.Role.ASSISTANT,
                conversation__is_deleted=False,
            )
            .first()
        )
        if not message:
            return Response(
                {
                    "success": False,
                    "message": "Message not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        message.feedback = feedback
        message.save(
            update_fields=[
                "feedback",
            ]
        )
        return Response(
            {
                "success": True,
                "message": "Feedback saved.",
                "feedback": feedback,
            }
        )





# ------------------------------------------------------ #
# ----------------------ADMIN API'S--------------------- #
# ------------------------------------------------------ #



from django.db.models import Count, Sum, Avg
from django.db.models.functions import TruncDate
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.pagination import PageNumberPagination

from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import (
    AIConversation,
    AIMessage,
    AIChatSettings,
)

from .serializers import (
    AIAdminSettingsSerializer,
    AIAdminConversationSerializer,
    AIAdminMessageSerializer,
)

# ============================================================
# COMMON
# ============================================================

class AdminPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

# ============================================================
# 1. DASHBOARD
# ============================================================

class AIAdminDashboardAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        total_conversations = AIConversation.objects.count()
        total_messages = AIMessage.objects.count()
        total_users = (
            AIConversation.objects
            .values("user")
            .distinct()
            .count()
        )
        today_messages = AIMessage.objects.filter(
            created_at__date=today
        ).count()
        today_conversations = AIConversation.objects.filter(
            created_at__date=today
        ).count()
        successful_messages = AIMessage.objects.filter(
            status=AIMessage.Status.SUCCESS
        ).count()
        failed_messages = AIMessage.objects.filter(
            status=AIMessage.Status.FAILED
        ).count()
        likes = AIMessage.objects.filter(
            feedback=AIMessage.Feedback.LIKE
        ).count()
        dislikes = AIMessage.objects.filter(
            feedback=AIMessage.Feedback.DISLIKE
        ).count()
        service_usage = (
            AIMessage.objects
            .values("service")
            .annotate(count=Count("id"))
            .order_by("-count")
        )

        return Response({
            "total_conversations": total_conversations,
            "total_messages": total_messages,
            "total_users": total_users,
            "today": {
                "messages": today_messages,
                "conversations": today_conversations,
            },
            "messages": {
                "successful": successful_messages,
                "failed": failed_messages,
            },
            "feedback": {
                "likes": likes,
                "dislikes": dislikes,
            },
            "service_usage": service_usage,
        })

# ============================================================
# 2 & 3. SETTINGS
# ============================================================

class AIAdminSettingsAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request):
        settings = AIChatSettings.get_solo()
        serializer = AIAdminSettingsSerializer(settings)
        return Response(serializer.data)

    def patch(self, request):
        settings = AIChatSettings.get_solo()
        serializer = AIAdminSettingsSerializer(
            settings,
            data=request.data,
            partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

# ============================================================
# 4. ALL CONVERSATIONS
# ============================================================

class AIAdminConversationListAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = (
            AIConversation.objects
            .select_related("user")
            .all()
            .order_by("-last_message_at", "-created_at")
        )

        # Search
        search = request.query_params.get("search")
        if search:
            queryset = queryset.filter(
                title__icontains=search
            )

        # Service filter
        service = request.query_params.get("service")
        if service:
            queryset = queryset.filter(
                active_service=service
            )

        # Archived filter
        is_archived = request.query_params.get("is_archived")
        if is_archived is not None:
            queryset = queryset.filter(
                is_archived=is_archived.lower() == "true"
            )

        # Deleted filter
        is_deleted = request.query_params.get("is_deleted")
        if is_deleted is not None:
            queryset = queryset.filter(
                is_deleted=is_deleted.lower() == "true"
            )

        # User filter
        user_id = request.query_params.get("user_id")
        if user_id:
            queryset = queryset.filter(
                user_id=user_id
            )

        paginator = AdminPagination()
        page = paginator.paginate_queryset(
            queryset,
            request
        )
        serializer = AIAdminConversationSerializer(
            page,
            many=True
        )
        return paginator.get_paginated_response(
            serializer.data
        )

# ============================================================
# 5. CONVERSATION DETAILS
# ============================================================

class AIAdminConversationDetailAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request, conversation_id):
        try:
            conversation = (
                AIConversation.objects
                .select_related("user")
                .get(id=conversation_id)
            )
        except AIConversation.DoesNotExist:
            return Response(
                {
                    "detail": "Conversation not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        conversation_data = AIAdminConversationSerializer(
            conversation
        ).data
        messages = (
            conversation.messages
            .all()
            .order_by("created_at")
        )
        message_data = AIAdminMessageSerializer(
            messages,
            many=True
        ).data

        return Response({
            "conversation": conversation_data,
            "messages": message_data
        })

# ============================================================
# 6. MESSAGE DETAILS
# ============================================================

class AIAdminMessageDetailAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request, message_id):
        try:
            message = (
                AIMessage.objects
                .select_related("conversation", "conversation__user")
                .get(id=message_id)
            )
        except AIMessage.DoesNotExist:
            return Response(
                {
                    "detail": "Message not found."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = AIAdminMessageSerializer(message)
        return Response(serializer.data)

# ============================================================
# 7. ANALYTICS
# ============================================================

class AIAdminAnalyticsAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        days = request.query_params.get("days", 7)

        try:
            days = int(days)
        except ValueError:
            days = 7

        if days not in [7, 30, 90]:
            days = 7

        start_date = today - timezone.timedelta(
            days=days - 1
        )
        messages = AIMessage.objects.filter(
            created_at__date__gte=start_date,
            created_at__date__lte=today
        )
        daily_messages = (
            messages
            .annotate(date=TruncDate("created_at"))
            .values("date")
            .annotate(count=Count("id"))
            .order_by("date")
        )
        service_usage = (
            messages
            .values("service")
            .annotate(count=Count("id"))
            .order_by("-count")
        )
        feedback = {
            "likes": messages.filter(
                feedback=AIMessage.Feedback.LIKE
            ).count(),
            "dislikes": messages.filter(
                feedback=AIMessage.Feedback.DISLIKE
            ).count(),
        }

        return Response({
            "period": {
                "days": days,
                "from": start_date,
                "to": today,
            },
            "daily_messages": daily_messages,
            "service_usage": service_usage,
            "feedback": feedback,
        })

# ============================================================
# 8. USAGE
# ============================================================

class AIAdminUsageAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # authentication_classes = [JWTAuthentication]
    # permission_classes = [IsAuthenticated]

    def get(self, request):
        messages = AIMessage.objects.filter(
            role=AIMessage.Role.ASSISTANT,
            status=AIMessage.Status.SUCCESS
        )
        total_requests = messages.count()
        usage = messages.aggregate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            average_latency=Avg("latency_ms"),
        )
        prompt_tokens = usage["prompt_tokens"] or 0
        completion_tokens = usage["completion_tokens"] or 0
        total_tokens = (
            prompt_tokens +
            completion_tokens
        )
        models = (
            messages
            .values("llm_model")
            .annotate(
                requests=Count("id"),
                prompt_tokens=Sum("prompt_tokens"),
                completion_tokens=Sum("completion_tokens"),
            )
            .order_by("-requests")
        )

        return Response({
            "total_requests": total_requests,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "average_latency_ms": round(
                usage["average_latency"] or 0,
                2
            ),
            "models": models,
        })
    




























#=============================================================
#=============================================================

import logging
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

import razorpay
from django.conf import settings
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.utils.dateparse import parse_date

from .models import (
    AIImageGenerationPlan,
    AIImageGenerationOrder,
    AIImageGenerationSubscription,
    AIImageGenerationCreditTransaction,
    AIImageGenerationRequest,
    AIImageGenerationImage,
)
from .serializers import (
    AIImageGenerationPlanSerializer,
    AIImageGenerationOrderSerializer,
    AIImageGenerationSubscriptionSerializer,
    AIImageGenerationRequestSerializer,
    AIImageGenerationCreateSerializer,
)
from .image_generation.s3_service import (
    upload_input_file,
    delete_object,
    get_image_url,
)
from django.contrib.auth import get_user_model

from .image_generation.image_service import (
    ImageGenerationQuotaError,
    get_generation_quota,
    reserve_generation_credits,
    process_generation,
)

logger = logging.getLogger(__name__)

def api_response(success, message, data=None, http_status=status.HTTP_200_OK):
    return Response(
        {"success": success, "message": message, "data": data},
        status=http_status,
    )

def get_razorpay_client():
    key_id = getattr(settings, "RAZORPAY_KEY_ID", None)
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", None)
    if not key_id or not key_secret:
        raise RuntimeError("Razorpay credentials are not configured.")
    return razorpay.Client(auth=(key_id, key_secret))


IMAGE_GENERATION_S3_PREFIX = "ai/image_generation/"


def get_image_cleanup_generations(data):
    from_date = data.get("from_date")
    to_date = data.get("to_date")
    before_date = data.get("before_date")

    current_tz = timezone.get_current_timezone()

    if before_date:
        if from_date or to_date:
            raise ValueError(
                "Use before_date or from_date/to_date, not both."
            )

        parsed_before = parse_date(before_date)

        if not parsed_before:
            raise ValueError("Invalid before_date. Use YYYY-MM-DD.")

        before_datetime = timezone.make_aware(
            datetime.combine(parsed_before, time.min),
            current_tz,
        )

        queryset = AIImageGenerationRequest.objects.filter(
            created_at__lt=before_datetime
        )

    elif from_date and to_date:
        parsed_from = parse_date(from_date)
        parsed_to = parse_date(to_date)

        if not parsed_from or not parsed_to:
            raise ValueError("Invalid date. Use YYYY-MM-DD.")

        if parsed_from > parsed_to:
            raise ValueError("from_date cannot be after to_date.")

        start_datetime = timezone.make_aware(
            datetime.combine(parsed_from, time.min),
            current_tz,
        )

        end_datetime = timezone.make_aware(
            datetime.combine(parsed_to + timedelta(days=1), time.min),
            current_tz,
        )

        queryset = AIImageGenerationRequest.objects.filter(
            created_at__gte=start_datetime,
            created_at__lt=end_datetime,
        )

    else:
        raise ValueError(
            "Provide before_date or both from_date and to_date."
        )

    return queryset.filter(
        status__in=[
            AIImageGenerationRequest.STATUS_COMPLETED,
            AIImageGenerationRequest.STATUS_PARTIAL,
            AIImageGenerationRequest.STATUS_FAILED,
        ]
    ).prefetch_related("generated_images").order_by("created_at", "id")


def get_cleanup_image_keys(generation):
    """
    Return only image keys inside the image-generation S3 prefix.
    """

    input_key = (generation.input_image_key or "").strip()

    input_keys = []
    generated_images = []

    if input_key:
        if input_key.startswith(IMAGE_GENERATION_S3_PREFIX):
            input_keys.append(input_key)

    for image in generation.generated_images.all():
        image_key = (image.image_key or "").strip()

        if image_key.startswith(IMAGE_GENERATION_S3_PREFIX):
            generated_images.append(image)

    return input_keys, generated_images


def _subscription_queryset(user):
    return AIImageGenerationSubscription.objects.filter(user=user).select_related(
        "plan", "order"
    )

class AIImageGenerationPlanCreateAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # permission_classes = [IsAdminUser]

    def post(self, request):
        serializer = AIImageGenerationPlanSerializer(data=request.data)
        if not serializer.is_valid():
            return api_response(False, "Validation failed.", serializer.errors,
                                status.HTTP_400_BAD_REQUEST)
        plan = serializer.save()
        return api_response(True, "AI image-generation plan created successfully.",
                            AIImageGenerationPlanSerializer(plan).data,
                            status.HTTP_201_CREATED)

class AIImageGenerationPlanListAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        plans = AIImageGenerationPlan.objects.filter(is_active=True).order_by("price", "id")
        serializer = AIImageGenerationPlanSerializer(plans, many=True)
        return api_response(True, "AI image-generation plans fetched successfully.",
                            serializer.data)

class AIImageGenerationPlanUpdateAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # permission_classes = [IsAdminUser]

    def post(self, request):
        plan_id = request.data.get("plan_id")
        if not plan_id:
            return api_response(False, "plan_id is required.", None,
                                status.HTTP_400_BAD_REQUEST)
        try:
            plan = AIImageGenerationPlan.objects.get(pk=plan_id)
        except AIImageGenerationPlan.DoesNotExist:
            return api_response(False, "Subscription plan not found.", None,
                                status.HTTP_404_NOT_FOUND)

        serializer = AIImageGenerationPlanSerializer(
            plan, data=request.data, partial=True
        )
        if not serializer.is_valid():
            return api_response(False, "Validation failed.", serializer.errors,
                                status.HTTP_400_BAD_REQUEST)
        plan = serializer.save()
        return api_response(True, "AI image-generation plan updated successfully.",
                            AIImageGenerationPlanSerializer(plan).data)

class AIImageGenerationPlanDeactivateAPIView(APIView):
    # Admin tools: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    # permission_classes = [IsAdminUser]

    def post(self, request):
        plan_id = request.data.get("plan_id")
        if not plan_id:
            return api_response(False, "plan_id is required.", None,
                                status.HTTP_400_BAD_REQUEST)
        try:
            plan = AIImageGenerationPlan.objects.get(pk=plan_id)
        except AIImageGenerationPlan.DoesNotExist:
            return api_response(False, "Subscription plan not found.", None,
                                status.HTTP_404_NOT_FOUND)

        plan.is_active = False
        plan.save(update_fields=["is_active", "updated_at"])
        return api_response(True, "AI image-generation plan deactivated successfully.",
                            AIImageGenerationPlanSerializer(plan).data)

class AIImageGenerationCreateOrderAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        plan_id = request.data.get("plan_id")
        if not plan_id:
            return api_response(False, "plan_id is required.", None,
                                status.HTTP_400_BAD_REQUEST)
        try:
            plan = AIImageGenerationPlan.objects.get(pk=plan_id, is_active=True)
        except AIImageGenerationPlan.DoesNotExist:
            return api_response(False, "Active subscription plan not found.", None,
                                status.HTTP_404_NOT_FOUND)

        if plan.price <= 0:
            return api_response(False, "Invalid subscription plan price.", None,
                                status.HTTP_400_BAD_REQUEST)

        try:
            client = get_razorpay_client()
            amount_paise = int(
                (plan.price * Decimal("100")).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            receipt = f"AIMG_{request.user.id}_{uuid.uuid4().hex[:12]}"
            razorpay_order = client.order.create({
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": {
                    "user_id": str(request.user.id),
                    "plan_id": str(plan.id),
                    "purpose": "AI_IMAGE_GENERATION_SUBSCRIPTION",
                },
            })
        except Exception:
            logger.exception("Razorpay order creation failed.")
            return api_response(False, "Unable to create payment order.", None,
                                status.HTTP_502_BAD_GATEWAY)

        order = AIImageGenerationOrder.objects.create(
            user=request.user,
            plan=plan,
            plan_name=plan.name,
            credits=plan.credits,
            duration_days=plan.duration_days,
            daily_image_limit=plan.daily_image_limit,
            weekly_image_limit=plan.weekly_image_limit,
            amount=plan.price,
            currency="INR",
            razorpay_order_id=razorpay_order["id"],
            status=AIImageGenerationOrder.STATUS_PENDING,
        )

        return api_response(
            True,
            "Razorpay order created successfully.",
            {
                "payment_record_id": order.id,
                "plan_id": plan.id,
                "plan_name": order.plan_name,
                "credits": order.credits,
                "duration_days": order.duration_days,
                "amount": str(order.amount),
                "amount_paise": amount_paise,
                "currency": "INR",
                "razorpay_order_id": order.razorpay_order_id,
                "razorpay_key_id": settings.RAZORPAY_KEY_ID,
            },
            status.HTTP_201_CREATED,
        )

class AIImageGenerationVerifyPaymentAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        razorpay_order_id = request.data.get("razorpay_order_id")
        razorpay_payment_id = request.data.get("razorpay_payment_id")
        razorpay_signature = request.data.get("razorpay_signature")

        if not all([razorpay_order_id, razorpay_payment_id, razorpay_signature]):
            return api_response(
                False,
                "razorpay_order_id, razorpay_payment_id and razorpay_signature are required.",
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        try:
            order = AIImageGenerationOrder.objects.get(
                razorpay_order_id=razorpay_order_id,
                user=request.user,
            )
        except AIImageGenerationOrder.DoesNotExist:
            return api_response(False, "Payment order not found.",
                                None, status.HTTP_404_NOT_FOUND)

        if order.status == AIImageGenerationOrder.STATUS_PAID:
            return api_response(
                True,
                "Payment already verified.",
                {
                    "order_id": order.id,
                    "subscription": AIImageGenerationSubscriptionSerializer(
                        order.subscription
                    ).data,
                },
            )

        try:
            client = get_razorpay_client()
            client.utility.verify_payment_signature({
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            })
            payment_details = client.payment.fetch(razorpay_payment_id)
        except razorpay.errors.SignatureVerificationError:
            return api_response(False, "Invalid Razorpay payment signature.",
                                None, status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Razorpay payment verification/fetch failed.")
            return api_response(False, "Unable to verify payment with Razorpay.",
                                None, status.HTTP_502_BAD_GATEWAY)

        expected_amount = int(
            (order.amount * Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        if (
            payment_details.get("status") != "captured"
            or payment_details.get("order_id") != razorpay_order_id
            or payment_details.get("currency") != order.currency
            or int(payment_details.get("amount") or 0) != expected_amount
        ):
            return api_response(
                False,
                "Payment is not captured or payment details do not match this order.",
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            locked_order = (
                AIImageGenerationOrder.objects
                .select_for_update()
                .select_related("plan", "user")
                .get(pk=order.pk, user=request.user)
            )

            if locked_order.status == AIImageGenerationOrder.STATUS_PAID:
                subscription = locked_order.subscription
            else:
                locked_order.razorpay_payment_id = razorpay_payment_id
                locked_order.razorpay_signature = razorpay_signature
                locked_order.status = AIImageGenerationOrder.STATUS_PAID
                locked_order.paid_at = now
                locked_order.save(update_fields=[
                    "razorpay_payment_id", "razorpay_signature",
                    "status", "paid_at", "updated_at",
                ])

                AIImageGenerationSubscription.objects.filter(
                    user=request.user, is_active=True
                ).update(is_active=False, updated_at=now)

                subscription = AIImageGenerationSubscription.objects.create(
                    user=request.user,
                    plan=locked_order.plan,
                    order=locked_order,
                    total_credits=locked_order.credits,
                    daily_image_limit=locked_order.daily_image_limit,
                    weekly_image_limit=locked_order.weekly_image_limit,
                    used_credits=0,
                    remaining_credits=locked_order.credits,
                    reserved_credits=0,
                    start_date=now,
                    end_date=now + timedelta(days=locked_order.duration_days),
                    is_active=True,
                )

                AIImageGenerationCreditTransaction.objects.create(
                    user=request.user,
                    subscription=subscription,
                    transaction_type=AIImageGenerationCreditTransaction.TYPE_CREDIT,
                    credits=locked_order.credits,
                    balance_after=locked_order.credits,
                    description=f"Subscription purchase: {locked_order.plan_name}.",
                )

        return api_response(
            True,
            "Payment verified and subscription activated successfully.",
            {
                "order": AIImageGenerationOrderSerializer(locked_order).data,
                "subscription": AIImageGenerationSubscriptionSerializer(
                    subscription
                ).data,
            },
        )

class AIImageGenerationCurrentSubscriptionAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        now = timezone.now()
        subscription = (
            _subscription_queryset(request.user)
            .filter(is_active=True, start_date__lte=now, end_date__gt=now)
            .first()
        )
        if not subscription:
            return api_response(True, "No active AI image-generation subscription.",
                                {"subscription": None})
        return api_response(
            True,
            "Current subscription fetched successfully.",
            AIImageGenerationSubscriptionSerializer(subscription).data,
        )

class AIImageGenerationCreditBalanceAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        now = timezone.now()
        subscription = (
            _subscription_queryset(request.user)
            .filter(is_active=True, start_date__lte=now, end_date__gt=now)
            .first()
        )
        if not subscription:
            return api_response(True, "No active subscription or available credits.", {
                "has_active_subscription": False,
                "total_credits": 0,
                "used_credits": 0,
                "remaining_credits": 0,
                "reserved_credits": 0,
                "days_remaining": 0,
                "end_date": None,
                **get_generation_quota(None, now),
            })

        return api_response(True, "Credit balance fetched successfully.", {
            "has_active_subscription": True,
            "subscription_id": subscription.id,
            "plan_name": subscription.plan.name,
            "total_credits": subscription.total_credits,
            "used_credits": subscription.used_credits,
            "remaining_credits": subscription.remaining_credits,
            "reserved_credits": subscription.reserved_credits,
            "days_remaining": subscription.days_remaining,
            "start_date": subscription.start_date,
            "end_date": subscription.end_date,
            **get_generation_quota(subscription, now),
        })

class AIImageGenerationCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = AIImageGenerationCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return api_response(False, "Validation failed.", serializer.errors,
                                status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        subscription = (
            AIImageGenerationSubscription.objects
            .filter(
                user=request.user,
                is_active=True,
                start_date__lte=now,
                end_date__gt=now,
            )
            .select_related("plan")
            .order_by("-created_at")
            .first()
        )
        if not subscription:
            return api_response(False, "An active AI image-generation subscription is required.",
                                None, status.HTTP_403_FORBIDDEN)

        data = serializer.validated_data
        uploaded_key = ""
        uploaded_file = data.get("image")

        if uploaded_file:
            extension = uploaded_file.name.rsplit(".", 1)[-1].lower() if "." in uploaded_file.name else "jpg"
            try:
                uploaded_key = upload_input_file(
                    uploaded_file.read(),
                    request.user.id,
                    uploaded_file.content_type,
                    extension,
                )
            except Exception:
                logger.exception("Input image upload failed.")
                return api_response(False, "Unable to upload input image.",
                                    None, status.HTTP_502_BAD_GATEWAY)

        try:
            with transaction.atomic():
                # Serialize purchases and image reservations for this user.
                get_user_model().objects.select_for_update().get(pk=request.user.pk)
                generation = AIImageGenerationRequest.objects.create(
                    user=request.user,
                    subscription=subscription,
                    input_image_key=uploaded_key,
                    input_image_mime_type=uploaded_file.content_type if uploaded_file else "image/jpeg",
                    product_name=data.get("product_name", ""),
                    description=data.get("description", ""),
                    custom_prompt=data.get("custom_prompt", ""),
                    image_style=data["image_style"],
                    requested_images=data["requested_images"],
                    status=AIImageGenerationRequest.STATUS_PENDING,
                )
                reserve_generation_credits(generation)
        except Exception as exc:
            if uploaded_key:
                try:
                    delete_object(uploaded_key)
                except Exception:
                    logger.exception("Unable to remove uploaded input image after failed reservation.")
            if isinstance(exc, ImageGenerationQuotaError):
                return api_response(
                    False, str(exc), exc.quota, status.HTTP_429_TOO_MANY_REQUESTS
                )
            message = str(exc)
            return api_response(False, message or "Unable to reserve image-generation credits.",
                                None, status.HTTP_400_BAD_REQUEST)

        # Run image generation directly in this API request.
        # No Celery worker or broker is required.
        try:
            generation = process_generation(generation.id)
        except Exception:
            logger.exception(
                "Synchronous image generation failed for request %s.",
                generation.id,
            )
            # The service normally handles individual image failures and refunds
            # failed-image credits. This response covers an unexpected service error.
            generation.refresh_from_db()
            return api_response(
                False,
                "Image generation could not be completed. Check the generation status before retrying.",
                AIImageGenerationRequestSerializer(generation).data,
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if generation.status == AIImageGenerationRequest.STATUS_PARTIAL:
            return api_response(
                True,
                "Image generation partially completed. Credits for failed images were refunded.",
                AIImageGenerationRequestSerializer(generation).data,
                status.HTTP_200_OK,
            )

        if generation.status == AIImageGenerationRequest.STATUS_FAILED:
            return api_response(
                False,
                "Image generation failed. Reserved credits were refunded.",
                AIImageGenerationRequestSerializer(generation).data,
                status.HTTP_502_BAD_GATEWAY,
            )

        return api_response(
            True,
            "Image generation completed successfully.",
            AIImageGenerationRequestSerializer(generation).data,
            status.HTTP_200_OK,
        )

class AIImageGenerationHistoryAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        active_images = AIImageGenerationImage.objects.filter(
            is_active=True
        ).order_by("image_index")

        generations = (
            AIImageGenerationRequest.objects
            .filter(user=request.user)
            .prefetch_related(
                Prefetch(
                    "generated_images",
                    queryset=active_images,
                    to_attr="active_generated_images",
                )
            )
            .order_by("-created_at")
        )
        serializer = AIImageGenerationRequestSerializer(generations, many=True)
        return api_response(True, "Image generation history fetched successfully.",
                            serializer.data)



class AIImageGenerationCleanupPreviewAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        try:
            generations = get_image_cleanup_generations(request.data)

            total_generations = 0
            original_count = 0
            generated_count = 0
            skipped_outside_prefix = 0

            unique_keys = set()
            generation_details = []

            for generation in generations.iterator(chunk_size=100):
                total_generations += 1

                original_image = None
                input_key = (generation.input_image_key or "").strip()

                if input_key:
                    if input_key.startswith(IMAGE_GENERATION_S3_PREFIX):
                        unique_keys.add(input_key)
                        original_count += 1

                        try:
                            image_url = get_image_url(input_key)
                        except Exception:
                            logger.exception(
                                "Unable to generate original image URL."
                            )
                            image_url = None

                        original_image = {
                            "image_url": image_url,
                        }
                    else:
                        skipped_outside_prefix += 1

                generated_image_details = []

                for image in generation.generated_images.all():
                    image_key = (image.image_key or "").strip()

                    if not image_key.startswith(IMAGE_GENERATION_S3_PREFIX):
                        skipped_outside_prefix += 1
                        continue

                    unique_keys.add(image_key)
                    generated_count += 1

                    try:
                        image_url = get_image_url(image_key)
                    except Exception:
                        logger.exception(
                            "Unable to generate URL for image %s",
                            image.id,
                        )
                        image_url = None

                    generated_image_details.append({
                        "image_id": image.id,
                        "image_index": image.image_index,
                        "image_url": image_url,
                    })

                generation_details.append({
                    "generation_id": generation.id,
                    "created_at": generation.created_at,
                    "completed_at": generation.completed_at,
                    "status": generation.status,
                    "original_image": original_image,
                    "generated_images": generated_image_details,
                })

            return api_response(
                True,
                "Image cleanup preview generated successfully.",
                {
                    "filters": {
                        "before_date": request.data.get("before_date"),
                        "from_date": request.data.get("from_date"),
                        "to_date": request.data.get("to_date"),
                    },
                    "total_generations": total_generations,
                    "original_images": original_count,
                    "generated_images": generated_count,
                    "total_unique_s3_objects": len(unique_keys),
                    "skipped_outside_image_generation_folder": (
                        skipped_outside_prefix
                    ),
                    "deletion_performed": False,
                    "generations": generation_details,
                },
            )

        except ValueError as exc:
            return api_response(
                False,
                str(exc),
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        except Exception as exc:
            logger.exception("Image cleanup preview failed.")

            return api_response(
                False,
                "Image cleanup preview failed.",
                {"error": str(exc)},
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )



class AIImageGenerationCleanupExecuteAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        if request.data.get("confirm") is not True:
            return api_response(
                False,
                "Set confirm=true to permanently delete images.",
                None,
                status.HTTP_400_BAD_REQUEST,
            )

        try:
            generations = get_image_cleanup_generations(request.data)

            total_generations = 0
            deleted_original = 0
            deleted_generated = 0
            failed_deletions = 0
            skipped_outside_prefix = 0
            deleted_keys = set()

            for generation in generations.iterator(chunk_size=100):
                total_generations += 1

                input_keys, generated_images = get_cleanup_image_keys(
                    generation
                )

                if generation.input_image_key and not input_keys:
                    skipped_outside_prefix += 1

                # Delete original uploaded image.
                for key in input_keys:
                    if key in deleted_keys:
                        generation.input_image_key = ""
                        generation.save(update_fields=["input_image_key"])
                        continue

                    try:
                        delete_object(key)
                        deleted_keys.add(key)

                        generation.input_image_key = ""
                        generation.save(update_fields=["input_image_key"])

                        deleted_original += 1

                    except Exception:
                        failed_deletions += 1
                        logger.exception(
                            "Original image cleanup failed for generation %s",
                            generation.id,
                        )

                # Delete generated images.
                for image in generated_images:
                    key = image.image_key

                    if key in deleted_keys:
                        image.is_active = False
                        image.save(update_fields=["is_active"])
                        continue

                    try:
                        delete_object(key)
                        deleted_keys.add(key)

                        image.is_active = False
                        image.save(update_fields=["is_active"])

                        deleted_generated += 1

                    except Exception:
                        failed_deletions += 1
                        logger.exception(
                            "Generated image cleanup failed for image %s",
                            image.id,
                        )

                skipped_outside_prefix += generation.generated_images.exclude(
                    image_key__startswith=IMAGE_GENERATION_S3_PREFIX
                ).count()

            return api_response(
                True,
                "Image cleanup execution completed.",
                {
                    "total_generations_processed": total_generations,
                    "original_images_deleted": deleted_original,
                    "generated_images_deleted": deleted_generated,
                    "total_s3_objects_deleted": len(deleted_keys),
                    "failed_deletions": failed_deletions,
                    "skipped_outside_image_generation_folder":
                        skipped_outside_prefix,
                    "database_history_preserved": True,
                },
            )

        except ValueError as exc:
            return api_response(
                False,
                str(exc),
                None,
                status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            logger.exception("Image cleanup execution failed.")
            return api_response(
                False,
                "Image cleanup could not be completed.",
                None,
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

