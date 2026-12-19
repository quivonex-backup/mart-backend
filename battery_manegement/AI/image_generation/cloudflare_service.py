import base64
import binascii
from io import BytesIO

import requests
from django.conf import settings
from PIL import Image, ImageOps


class CloudflareImageGenerationError(Exception):
    pass


def _prepare_reference_image(image_bytes):
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            reference = ImageOps.exif_transpose(source).convert("RGBA")
            reference.thumbnail((511, 511), Image.Resampling.LANCZOS)
            with BytesIO() as output:
                reference.save(output, format="PNG")
                return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise CloudflareImageGenerationError(
            "The reference image could not be processed."
        ) from exc


def generate_image(prompt, input_image_bytes=None, input_mime_type="image/jpeg"):
    account_id = settings.CLOUDFLARE_ACCOUNT_ID
    api_token = settings.CLOUDFLARE_API_TOKEN
    model = settings.CLOUDFLARE_IMAGE_MODEL

    if not all((account_id, api_token, model)):
        raise CloudflareImageGenerationError(
            "Cloudflare image generation is not configured."
        )

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    # Use multipart encoding even when the prompt is the only field.
    fields = {
        "prompt": (None, prompt),
        "width": (None, "512"),
        "height": (None, "512"),
    }
    if input_image_bytes is not None:
        fields["input_image_0"] = (
            "reference.png",
            _prepare_reference_image(input_image_bytes),
            "image/png",
        )

    try:
        response = requests.post(
            url,
            headers={"Authorization": f"Bearer {api_token}"},
            files=fields,
            timeout=(5, 45),
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise CloudflareImageGenerationError(
            "Cloudflare image generation is temporarily unavailable."
        ) from exc

    if response.status_code == 429:
        raise CloudflareImageGenerationError(
            "Cloudflare image generation reached a usage limit. Try again later."
        )
    if not 200 <= response.status_code < 300:
        raise CloudflareImageGenerationError(
            f"Cloudflare image generation failed (HTTP {response.status_code})."
        )

    try:
        payload = response.json()
        if payload.get("success") is not True:
            raise ValueError("Cloudflare returned an unsuccessful result.")
        image_bytes = base64.b64decode(payload["result"]["image"], validate=True)
        with Image.open(BytesIO(image_bytes)) as generated:
            mime_type = generated.get_format_mimetype()
            generated.verify()
        if not mime_type or not mime_type.startswith("image/"):
            raise ValueError("Cloudflare returned an unknown image format.")
    except (
        AttributeError, binascii.Error, KeyError, OSError, TypeError, ValueError,
        Image.DecompressionBombError,
    ) as exc:
        raise CloudflareImageGenerationError(
            "Cloudflare did not return a valid image."
        ) from exc

    return {"data": image_bytes, "mime_type": mime_type}
