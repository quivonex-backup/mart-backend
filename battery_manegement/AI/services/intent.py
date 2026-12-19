import json
import logging
import re

from AI.prompts.intent import INTENT_PROMPT

logger = logging.getLogger(__name__)

GENERAL_INTENT = {
    "service": "general",
    "intent": "conversation",
    "filters": {},
    "sort": None,
    "limit": None,
}


class IntentService:
    ALLOWED_SERVICES = {"general", "mart", "remart", "realestate"}
    VALID_COMBINATIONS = {
        "general": {"conversation", "out_of_scope"},
        "mart": {
            "search_products", "product_details", "cart", "orders",
            "order_details", "cart_and_orders",
        },
        "remart": {"search_listings", "listing_details"},
        "realestate": {"search_properties", "property_details"},
    }

    def __init__(self, llm):
        self.llm = llm

    @staticmethod
    def _make_intent(service, intent, filters=None, sort=None, limit=None):
        return {
            "service": service,
            "intent": intent,
            "filters": filters or {},
            "sort": sort,
            "limit": limit,
        }

    @classmethod
    def _fallback_intent(cls, message: str, context_state: dict | None = None) -> dict:
        """Best-effort deterministic routing when the model is unavailable or invalid."""
        text = (message or "").lower()
        context_state = context_state if isinstance(context_state, dict) else {}

        # Explicit service names take precedence over generic words like "product".
        if re.search(r"\b(re[\s-]?mart)\b", text):
            return cls._make_intent("remart", "search_listings")

        if re.search(
            r"\b(real[\s-]?estate|properties|property|apartments?|flats?|bhk|"
            r"residential plots?|house for sale|house for rent)\b",
            text,
        ):
            return cls._make_intent("realestate", "search_properties")

        has_cart = bool(re.search(r"\b(cart|shopping cart)\b", text))
        has_order = bool(re.search(
            r"\b(orders?|ordered|purchased|bought|order history|purchase history|"
            r"my purchases|my orders)\b", text
        ))
        if has_cart and has_order:
            return cls._make_intent("mart", "cart_and_orders")
        if has_cart:
            return cls._make_intent("mart", "cart")
        if has_order:
            if re.search(r"\b(status|details?|track|tracking|payment|order\s*(id|number))\b", text):
                return cls._make_intent("mart", "order_details")
            return cls._make_intent("mart", "orders")

        if re.search(r"\b(product|products|sku|brand|category|in stock|stock)\b", text):
            return cls._make_intent("mart", "search_products")

        # Context can help with short follow-up questions, but only if it identifies a domain.
        active_service = context_state.get("service") or context_state.get("active_service")
        if active_service == "remart":
            return cls._make_intent("remart", "search_listings", context_state)
        if active_service == "realestate":
            return cls._make_intent("realestate", "search_properties", context_state)
        if active_service == "mart":
            return cls._make_intent("mart", "search_products", context_state)

        return cls._make_intent("general", "out_of_scope")

    def extract(
        self,
        message: str,
        context_state: dict | None = None,
        summary: str = "",
    ) -> dict:
        context_state = context_state if isinstance(context_state, dict) else {}
        fallback = self._fallback_intent(message, context_state)

        context_text = json.dumps(context_state, ensure_ascii=False, default=str)[:1200]
        summary_text = (summary or "")[:700]
        messages = [
            {"role": "system", "content": INTENT_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Context state: {context_text or '{}'}\n"
                    f"Previous summary: {summary_text or 'None'}\n"
                    f"Latest user message: {message.strip()}"
                ),
            },
        ]

        try:
            result = self.llm.generate(
                messages=messages,
                temperature=0.0,
                response_format="json",
                max_tokens=250,
            )
            raw = (result.get("text") or "").strip()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Intent response must be a JSON object.")

            service = data.get("service")
            intent = data.get("intent")
            if service not in self.ALLOWED_SERVICES:
                raise ValueError(f"Invalid intent service: {service!r}")
            if intent not in self.VALID_COMBINATIONS.get(service, set()):
                raise ValueError(f"Invalid service/intent combination: {service!r}/{intent!r}")

            filters = data.get("filters")
            if not isinstance(filters, dict):
                filters = {}
            filters = {
                str(key): value
                for key, value in filters.items()
                if value is not None
                and isinstance(value, (str, int, float, bool, list, dict))
            }

            sort = data.get("sort")
            if not isinstance(sort, str):
                sort = None

            limit = data.get("limit")
            if limit is not None:
                try:
                    limit = int(limit)
                    if limit <= 0:
                        limit = None
                except (TypeError, ValueError):
                    limit = None

            normalized = {
                "service": service,
                "intent": intent,
                "filters": filters,
                "sort": sort,
                "limit": limit,
            }
            return {
                "data": normalized,
                "model": result.get("model", ""),
                "prompt_tokens": result.get("prompt_tokens", 0),
                "completion_tokens": result.get("completion_tokens", 0),
            }

        except Exception:
            logger.exception("Intent extraction failed; using deterministic fallback.")
            return {
                "data": fallback,
                "model": "intent-fallback",
                "prompt_tokens": 0,
                "completion_tokens": 0,
            }
