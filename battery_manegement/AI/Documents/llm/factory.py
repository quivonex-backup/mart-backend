
import os

from AI.llm.ollama import OllamaClient
from AI.llm.gemini import GeminiClient


def get_llm():
    provider = (
        # os.getenv("AI_PROVIDER") or "ollama"
        "ollama"
    ).strip().lower()

    if provider == "ollama":
        return OllamaClient()

    if provider == "gemini":
        return GeminiClient()

    raise ValueError(
        f"Unsupported AI_PROVIDER: {provider!r}. "
        "Supported providers: ollama, gemini."
    )
