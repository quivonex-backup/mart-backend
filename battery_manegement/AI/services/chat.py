import json
import logging
import re
import time

from django.utils import timezone

from AI.llm.factory import get_llm
from AI.models import AIConversation, AIMessage, AIChatSettings
from AI.prompts.system import SYSTEM_PROMPT
from .intent import IntentService
from .memory import MemoryService
from .domains import ProductDomain, RealEstateDomain, ReMartDomain

logger = logging.getLogger(__name__)


# Fast paths only for unambiguous greetings. Everything else is handled below.
_GREETING_RE = re.compile(
    r"^(hi|hii+|hello|hey|good morning|good afternoon|good evening|"
    r"thanks|thank you|thx|good night)[!. ,]*$",
    re.IGNORECASE,
)

_CART_RE = re.compile(r"\b(cart|shopping cart)\b", re.IGNORECASE)
_ORDER_RE = re.compile(
    r"\b(orders?|ordered|purchased|bought|order history|purchase history|"
    r"my purchases|my orders|items i bought|products i ordered|"
    r"what i ordered|what have i ordered)\b",
    re.IGNORECASE,
)

# Domain signals avoid paying for intent classification on ordinary general chat.
_DOMAIN_RE = re.compile(
    r"\b(product|products|sku|brand|category|in stock|stock|cart|"
    r"orders?|ordered|purchased|bought|listing|listings|remart|bazaar|"
    r"property|properties|real estate|flat|flats|apartment|apartments|"
    r"house|houses|bhk|bedroom|bedrooms|rent|rental|buy a home|"
    r"property price|plot|plots|builder|amenities|cheapest|price range)\b",
    re.IGNORECASE,
)
_FOLLOWUP_RE = re.compile(
    r"\b(those|them|these|same|cheaper|cheapest|more|other ones|"
    r"show more|next|nearby|in that area|with that|under that budget)\b",
    re.IGNORECASE,
)


class ChatService:
    def __init__(self):
        self.llm = get_llm()
        self.intent_service = IntentService(self.llm)
        self.memory_service = MemoryService()
        self.product_domain = ProductDomain()
        self.realestate_domain = RealEstateDomain()
        self.remart_domain = ReMartDomain()

    def chat(self, user, message: str, conversation_id=None):
        start_time = time.monotonic()
        settings_obj = AIChatSettings.get_solo()

        if not settings_obj.is_enabled:
            raise ValueError("AI assistant is currently disabled.")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Message cannot be empty.")

        message = message.strip()
        if len(message) > settings_obj.max_message_length:
            raise ValueError("Message is too long.")

        conversation = self._get_conversation(user, conversation_id)

        user_message = AIMessage.objects.create(
            conversation=conversation,
            role=AIMessage.Role.USER,
            content=message,
        )
        conversation.message_count += 1
        conversation.last_message_at = timezone.now()
        conversation.save(update_fields=[
            "message_count", "last_message_at", "updated_at",
        ])

        # Greetings and thanks use a fast path; no LLM call is needed.
        if _GREETING_RE.fullmatch(message):
            assistant_content = self._greeting_response(message)
            intent = self._intent("general", "conversation")
            self.memory_service.update_context(conversation, intent)
            llm_result = {
                "model": "fast-path",
                "prompt_tokens": 0,
                "completion_tokens": 0,
            }
            domain_result = {"items": [], "cards": []}
        else:
            intent = self._resolve_intent(message, conversation, settings_obj)
            service = intent.get("service", "general")
            intent_name = intent.get("intent", "conversation")
            filters = intent.get("filters") or {}
            if not isinstance(filters, dict):
                filters = {}

            if intent_name in ("orders", "cart_and_orders"):
                limit = None
            else:
                requested_limit = intent.get("limit") or settings_obj.max_results_per_query
                try:
                    requested_limit = int(requested_limit)
                except (TypeError, ValueError):
                    requested_limit = settings_obj.max_results_per_query
                if requested_limit <= 0:
                    requested_limit = settings_obj.max_results_per_query
                limit = min(requested_limit, settings_obj.max_results_per_query)

            self._validate_service(service, settings_obj)
            self.memory_service.update_context(conversation, intent)

            # Out-of-scope requests never reach domain execution or the LLM.
            if intent_name == "out_of_scope":
                domain_result = {"items": [], "cards": []}
                assistant_content = (
                    "I can help only with QNX-related queries, including "
                    "QNX Mart, QNX ReMart, and QNX Real Estate. "
                    "What would you like help with?"
                )
                llm_result = {
                    "model": "scope-check",
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                }
            else:
                # Execute the selected domain exactly once.
                if service == "general":
                    domain_result = {"items": [], "cards": []}
                else:
                    domain_result = self._execute_domain(
                        user=user,
                        service=service,
                        intent=intent_name,
                        filters=filters,
                        limit=limit,
                    )

                if not isinstance(domain_result, dict):
                    domain_result = {"items": [], "cards": []}

                history = self.memory_service.build_history(
                    conversation=conversation,
                    limit=settings_obj.history_window,
                )
                llm_messages = [{"role": "system", "content": SYSTEM_PROMPT}]

                if conversation.summary:
                    llm_messages.append({
                        "role": "user",
                        "content": "Previous conversation summary:\n" + conversation.summary,
                    })
                llm_messages.extend(history)

                if service != "general":
                    results_text = self._format_results(domain_result)
                    if intent_name in ("orders", "cart_and_orders", "order_details"):
                        instructions = (
                            "Use these results as the source of truth for the authenticated user's "
                            "cart and order information. For each order, include the order number, "
                            "product name(s), quantity, total amount, payment method, and payment "
                            "status when supplied. Do not mention the order/shipping status. If the "
                            "relevant list is empty, say no matching records were found. Never invent "
                            "order IDs, products, prices, quantities, or payment details."
                            "Display all monetary amounts in INR (₹) using Indian number grouping."
                        )
                    else:
                        instructions = (
                            "Answer using the supplied application results. Never invent products, "
                            "properties, listings, prices, or availability. If there are no matching "
                            "records, say so. Display QNX platform prices in INR (₹), preserving "
                            "the supplied numeric values and using Indian number grouping."
                        )
                    llm_messages.append({
                        "role": "user",
                        "content": f"Application results:\n{results_text}\n\n{instructions}",
                    })

                # Generate a response only for in-scope requests.
                try:
                    llm_result = self.llm.generate(
                        messages=llm_messages,
                        temperature=0.3,
                        max_tokens=400,
                    )
                    assistant_content = (llm_result.get("text") or "").strip()
                    if not assistant_content:
                        raise RuntimeError("The AI model returned an empty response.")
                except Exception:
                    logger.exception(
                        "Final response generation failed: service=%s intent=%s",
                        service,
                        intent_name,
                    )
                    assistant_content = self._fallback_answer(
                        service=service,
                        intent=intent_name,
                        domain_result=domain_result,
                    )
                    llm_result = {
                        "model": "application-fallback",
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                    }

        # Save the assistant response for every path, including greetings and out-of-scope.
        latency_ms = int((time.monotonic() - start_time) * 1000)
        cards = domain_result.get("cards", []) if isinstance(domain_result, dict) else []
        if not isinstance(cards, list):
            cards = []
        ref_map = self._build_ref_map(cards)

        assistant_message = AIMessage.objects.create(
            conversation=conversation,
            role=AIMessage.Role.ASSISTANT,
            content=assistant_content,
            service=intent.get("service", "general"),
            intent_data=intent,
            cards=cards,
            ref_map=ref_map,
            status=AIMessage.Status.SUCCESS,
            llm_model=llm_result.get("model", ""),
            prompt_tokens=llm_result.get("prompt_tokens", 0),
            completion_tokens=llm_result.get("completion_tokens", 0),
            latency_ms=latency_ms,
        )

        conversation.message_count += 1
        conversation.last_message_at = timezone.now()
        if not conversation.title:
            conversation.title = message[:255]
        conversation.save(update_fields=[
            "message_count", "last_message_at", "title", "updated_at",
        ])

        return {
            "conversation": conversation,
            "user_message": user_message,
            "assistant_message": assistant_message,
        }

    @staticmethod
    def _greeting_response(message):
        lowered = message.lower().strip(" .,! ")
        if lowered in {"thanks", "thank you", "thx"}:
            return "You're welcome! How can I help with QNX today?"
        if lowered == "good night":
            return "Good night! I'm here whenever you need QNX-related help."
        return (
            "Hi! I'm the QNX Mart AI Assistant. I can help with QNX Mart, "
            "QNX ReMart, and QNX Real Estate. What do you need help with?"
        )


    @staticmethod
    def _fallback_answer(service, intent, domain_result):
        """Build a safe, basic response from application data if Ollama fails."""
        if not isinstance(domain_result, dict):
            domain_result = {}

        if intent == "cart_and_orders":
            cart = domain_result.get("cart") or {}
            orders_data = domain_result.get("orders") or {}
            cart_items = cart.get("items") or []
            order_items = orders_data.get("orders") or []
            cart_count = cart.get("count", len(cart_items))
            order_count = orders_data.get("count", len(order_items))
            lines = [
                f"Your cart has {cart_count} item(s), and your account has "
                f"{order_count} order(s)."
            ]
            if order_items:
                lines.append("Your orders:")
                for order in order_items:
                    if not isinstance(order, dict):
                        continue
                    product_items = order.get("items") or []
                    product_text = ", ".join(
                        f"{item.get('product', 'Product')} (quantity: {item.get('quantity', 1)})"
                        for item in product_items
                        if isinstance(item, dict)
                    ) or "Product details unavailable"
                    order_number = order.get("order_number") or order.get("order_id", "")
                    lines.append(
                        f"- Order {order_number}: {product_text}; "
                        f"total ₹{order.get('total_amount', 'N/A')}"
                    )
            return "\n".join(lines)

        if intent == "cart":
            items = domain_result.get("items") or []
            if not items:
                return "Your cart is currently empty."
            lines = ["Here is what is in your cart:"]
            for item in items:
                if isinstance(item, dict):
                    lines.append(
                        f"- {item.get('product', 'Product')} "
                        f"(quantity: {item.get('quantity', 1)})"
                    )
            return "\n".join(lines)

        if intent in ("orders", "order_details"):
            orders = domain_result.get("orders") or []
            if not orders:
                return "No matching orders were found in your account."
            lines = ["Here are your orders:"]
            for order in orders:
                if not isinstance(order, dict):
                    continue
                product_items = order.get("items") or []
                product_text = ", ".join(
                    f"{item.get('product', 'Product')} (quantity: {item.get('quantity', 1)})"
                    for item in product_items
                    if isinstance(item, dict)
                ) or "Product details unavailable"
                order_number = order.get("order_number") or order.get("order_id", "")
                lines.append(
                    f"- Order {order_number}: {product_text}; "
                    f"total ₹{order.get('total_amount', 'N/A')}"
                )
            return "\n".join(lines)

        cards = domain_result.get("cards") or []
        items = domain_result.get("items") or []
        records = cards or items
        if records:
            labels = {
                "mart": "QNX Mart products",
                "remart": "QNX ReMart listings",
                "realestate": "properties",
            }
            lines = [f"Here are the {labels.get(service, 'results')} I found:"]
            for item in records:
                if not isinstance(item, dict):
                    continue
                title = item.get("title") or item.get("name") or "Untitled"
                price = item.get("price")
                if price is None and isinstance(item.get("pricing"), list) and item["pricing"]:
                    price = item["pricing"][0].get("base_price")
                line = f"- {title}"
                if price is not None:
                    line += f" — ₹{price}"
                url = item.get("url")
                if url:
                    line += f"\n  {url}"
                lines.append(line)
            if len(lines) > 1:
                return "\n".join(lines)

        if service == "general":
            return (
                "Sorry, I couldn't process that request right now. "
                "Please try rephrasing your question."
            )
        return "I couldn't find matching records for that request."

    def _resolve_intent(self, message, conversation, settings_obj):
        message_lower = message.lower()
        has_cart = bool(_CART_RE.search(message))
        has_order = bool(_ORDER_RE.search(message))

        # Deterministic routing for clear cart/order requests.
        if has_cart and has_order:
            return self._intent("mart", "cart_and_orders")
        if has_order:
            # Let the classifier extract an order identifier for a specific-order request.
            asks_specific_order = bool(re.search(
                r"\b(status|details?|track|tracking|payment|order\s*(id|number)|"
                r"where is my order|when will my order)\b",
                message_lower,
            ))
            if not asks_specific_order:
                return self._intent("mart", "orders")
        elif has_cart:
            return self._intent("mart", "cart")

        # Explicit service names take precedence over ambiguous words like "product".
        if re.search(r"\b(re[\s-]?mart)\b", message_lower):
            return self._intent("remart", "search_listings")

        if re.search(
            r"\b(real[\s-]?estate|properties|property|apartments?|flats?|bhk|"
            r"residential plots?)\b",
            message_lower,
        ):
            return self._intent("realestate", "search_properties")

        active_service = conversation.active_service
        context = conversation.context_state or {}
        has_domain_signal = bool(_DOMAIN_RE.search(message))
        is_followup = bool(_FOLLOWUP_RE.search(message))

        # Avoid the classifier call for ordinary conversation/general knowledge.
        # Keep classification for explicit domain queries and contextual follow-ups.
        if not has_domain_signal and not (
            active_service in {"mart", "remart", "realestate"}
            and is_followup and context
        ):
            if _GREETING_RE.fullmatch(message):
                return self._intent("general", "conversation")

            return self._intent("general", "out_of_scope")

        result = self.intent_service.extract(
            message=message,
            context_state=context,
            summary=conversation.summary,
        )
        data = result.get("data")
        if not isinstance(data, dict):
            return self._intent("general", "conversation")

        data.setdefault("service", "general")
        data.setdefault("intent", "conversation")
        data.setdefault("filters", {})
        data.setdefault("sort", None)
        data.setdefault("limit", None)

        # Preserve context for common follow-ups when the classifier omits the service.
        if (
            data.get("service") == "general"
            and active_service in {"mart", "remart", "realestate"}
            and is_followup and context
        ):
            data["service"] = active_service
            data["filters"] = {**context, **(data.get("filters") or {})}
            if active_service == "mart":
                data["intent"] = "search_products"
            elif active_service == "remart":
                data["intent"] = "search_listings"
            else:
                data["intent"] = "search_properties"
        elif (
            data.get("service") == active_service
            and active_service in {"mart", "remart", "realestate"}
            and is_followup and context
        ):
            # Carry forward earlier filters for follow-up searches such as "show cheaper ones".
            data["filters"] = {**context, **(data.get("filters") or {})}

        return data

    @staticmethod
    def _intent(service, intent):
        return {
            "service": service,
            "intent": intent,
            "filters": {},
            "sort": None,
            "limit": None,
        }

    def _get_conversation(self, user, conversation_id=None):
        if conversation_id:
            conversation = AIConversation.objects.filter(
                id=conversation_id, user=user, is_deleted=False,
            ).first()
            if not conversation:
                raise ValueError("Conversation not found.")
            return conversation
        return AIConversation.objects.create(user=user, title="")

    def _validate_service(self, service, settings_obj):
        if service == "mart" and not settings_obj.mart_enabled:
            raise ValueError("QNX Mart assistant is disabled.")
        if service == "remart" and not settings_obj.remart_enabled:
            raise ValueError("QNX ReMart assistant is disabled.")
        if service == "realestate" and not settings_obj.realestate_enabled:
            raise ValueError("Real Estate assistant is disabled.")
        if service not in {"general", "mart", "remart", "realestate"}:
            raise ValueError(f"Unsupported AI service: {service}")

    def _execute_domain(self, user, service, intent, filters, limit):
        if service == "mart":
            if intent == "cart_and_orders":
                return {
                    "cart": self.product_domain.get_cart(user=user),
                    "orders": self.product_domain.get_orders(user=user, limit=None),
                    "cards": [],
                }
            if intent == "search_products":
                return self.product_domain.search_products(filters=filters, limit=limit)
            if intent == "product_details":
                product = self.product_domain.get_product(slug=filters.get("slug"))
                return {"items": [product] if product else [], "cards": []}
            if intent == "cart":
                return self.product_domain.get_cart(user=user)
            if intent in ("orders", "order_details"):
                order_id = filters.get("order_id")
                if intent == "order_details" and order_id:
                    order = self.product_domain.get_order(user=user, order_id=order_id)
                    return {"orders": [order] if order else [], "count": 1 if order else 0, "cards": []}
                return self.product_domain.get_orders(user=user, limit=None)

        if service == "realestate":
            if intent == "search_properties":
                return self.realestate_domain.search_properties(filters=filters, limit=limit)
            if intent == "property_details":
                prop = self.realestate_domain.get_property(slug=filters.get("slug"))
                return {"items": [prop] if prop else [], "cards": []}

        if service == "remart":
            if intent == "search_listings":
                return self.remart_domain.search_listings(filters=filters, limit=limit)
            if intent == "listing_details":
                listing = self.remart_domain.get_listing(slug=filters.get("slug"))
                return {"items": [listing] if listing else [], "cards": []}

        return {"items": [], "cards": []}

    @staticmethod
    def _format_results(result):
        safe_result = {key: value for key, value in result.items() if key != "ref_map"}
        return json.dumps(safe_result, ensure_ascii=False, default=str)

    def _build_ref_map(self, cards):
        ref_map = {}
        for card in cards:
            if not isinstance(card, dict):
                continue
            ref = card.get("ref")
            if not ref:
                continue
            card_type = card.get("type")
            if card_type == "product":
                ref_map[ref] = {"model": "product", "pk": self._extract_pk(ref)}
            elif card_type == "property":
                ref_map[ref] = {"model": "property", "pk": self._extract_pk(ref)}
            elif card_type == "remart_listing":
                ref_map[ref] = {"model": "bazaar_listing", "pk": self._extract_pk(ref)}
        return ref_map

    @staticmethod
    def _extract_pk(ref):
        digits = "".join(ch for ch in str(ref) if ch.isdigit())
        if not digits:
            raise ValueError(f"Cannot extract primary key from reference: {ref}")
        return int(digits)
