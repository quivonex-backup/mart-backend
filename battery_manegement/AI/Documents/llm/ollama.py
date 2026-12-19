import json
import logging
import os
import socket
import urllib.error
import urllib.request

from AI.llm.base import BaseLLM

logger = logging.getLogger(__name__)


class OllamaClient(BaseLLM):
    """Ollama provider implementing the project's BaseLLM contract."""

    def __init__(self):
        self.base_url = os.getenv(
            "OLLAMA_BASE_URL", "http://127.0.0.1:11434"
        ).rstrip("/")
        self.model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
        # self.timeout = int(os.getenv("OLLAMA_TIMEOUT", "1200"))
        self.timeout = int("1200")
        self.keep_alive = os.getenv("OLLAMA_KEEP_ALIVE", "10m")
        self.default_max_tokens = int(os.getenv("OLLAMA_MAX_TOKENS", "400"))
        self.context_length = int(os.getenv("OLLAMA_NUM_CTX", "4096"))

    def generate(
        self,
        messages,
        temperature=0.3,
        max_tokens=None,
        response_format=None,
    ) -> dict:
        if not isinstance(messages, list) or not messages:
            raise ValueError("messages must be a non-empty list.")

        options = {
            "temperature": temperature,
            "num_predict": (
                max_tokens if max_tokens is not None else self.default_max_tokens
            ),
            "num_ctx": self.context_length,
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": options,
        }

        # JSON mode is used for intent extraction only.
        if response_format == "json":
            payload["format"] = "json"
        elif isinstance(response_format, dict) and response_format.get("type") == "json_object":
            payload["format"] = "json"
        elif isinstance(response_format, dict):
            payload["format"] = response_format

        request = urllib.request.Request(
            url=f"{self.base_url}/api/chat",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))

            message_data = result.get("message") or {}
            content = message_data.get("content") or ""
            if not content.strip():
                raise RuntimeError("Ollama returned an empty response.")

            return {
                "text": content,
                "model": result.get("model", self.model),
                "prompt_tokens": result.get("prompt_eval_count", 0),
                "completion_tokens": result.get("eval_count", 0),
            }

        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            logger.error("Ollama HTTP error %s: %s", exc.code, error_body[:1000])
            raise RuntimeError(
                f"Ollama returned HTTP {exc.code}: {error_body[:1000]}"
            ) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            logger.exception("Could not complete request to Ollama at %s", self.base_url)
            raise RuntimeError(
                "Could not connect to or receive a timely response from Ollama. "
                "Check that Ollama is running, the model is available, and "
                "OLLAMA_BASE_URL/OLLAMA_TIMEOUT are correct."
            ) from exc
        except json.JSONDecodeError as exc:
            logger.exception("Invalid JSON response from Ollama.")
            raise RuntimeError("Ollama returned an invalid JSON response.") from exc
