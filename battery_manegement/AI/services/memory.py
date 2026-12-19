from AI.models import AIMessage


class MemoryService:
    """Build bounded conversation history and maintain follow-up context."""

    def get_recent_messages(self, conversation, limit: int = 6):
        limit = max(1, int(limit))
        return list(conversation.messages.order_by("-created_at")[:limit])[::-1]

    def build_history(self, conversation, limit: int = 6):
        messages = self.get_recent_messages(conversation, limit)
        history = []

        for message in messages:
            role = (
                "assistant"
                if message.role == AIMessage.Role.ASSISTANT
                else "user"
            )
            content = message.content or ""
            if len(content) > 2500:
                content = content[:2500] + "..."
            history.append({"role": role, "content": content})

        return history

    def update_context(self, conversation, intent_data: dict):
        if not isinstance(intent_data, dict):
            return

        service = intent_data.get("service")
        filters = intent_data.get("filters") or {}
        if not isinstance(filters, dict):
            filters = {}

        context = conversation.context_state or {}
        if not isinstance(context, dict):
            context = {}

        # Store the active service explicitly so follow-up routing can use it.
        if service:
            conversation.active_service = service
            context["service"] = service

        # Preserve prior filters unless replaced by a new non-null value.
        context.update({
            key: value
            for key, value in filters.items()
            if value is not None
        })

        # Avoid unbounded context growth.
        if len(context) > 50:
            context = dict(list(context.items())[-50:])

        conversation.context_state = context
        conversation.save(update_fields=[
            "active_service", "context_state", "updated_at",
        ])

    def should_summarize(self, conversation, threshold: int):
        return conversation.message_count >= threshold
