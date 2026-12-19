import logging

from django.conf import settings
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

_client = None


class GeminiImageGenerationError(Exception):
    pass


def _get_client():
    global _client

    if _client is None:
        api_key = settings.GEMINI_API_KEY

        if not api_key:
            raise GeminiImageGenerationError(
                "Gemini API key is not configured."
            )

        _client = genai.Client(api_key=api_key)

    return _client


def generate_image(prompt, input_image_bytes=None, input_mime_type="image/jpeg"):
    try:
        contents = [prompt]

        if input_image_bytes:
            contents.append(
                types.Part.from_bytes(
                    data=input_image_bytes,
                    mime_type=input_mime_type,
                )
            )

        response = _get_client().models.generate_content(
            model=settings.GEMINI_IMAGE_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE", "TEXT"],
            ),
        )

        for candidate in response.candidates or []:
            for part in candidate.content.parts or []:
                if part.inline_data and part.inline_data.data:
                    return {
                        "data": part.inline_data.data,
                        "mime_type": part.inline_data.mime_type,
                    }

        raise GeminiImageGenerationError(
            "Gemini did not return an image."
        )

    except GeminiImageGenerationError:
        raise

    except Exception as exc:
        logger.exception("Gemini image generation failed")

        raise GeminiImageGenerationError(
            "Gemini image generation failed."
        ) from exc
