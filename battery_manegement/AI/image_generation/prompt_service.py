from ..models import AIImageGenerationRequest

STYLE_STUDIO = AIImageGenerationRequest.STYLE_STUDIO
STYLE_LIFESTYLE = AIImageGenerationRequest.STYLE_LIFESTYLE
STYLE_ADVERTISING = AIImageGenerationRequest.STYLE_ADVERTISING
STYLE_CLOSEUP = AIImageGenerationRequest.STYLE_CLOSEUP
STYLE_CUSTOM = AIImageGenerationRequest.STYLE_CUSTOM


STYLE_PROMPTS = {
    STYLE_STUDIO: (
        "Create a premium e-commerce studio product photograph with a clean "
        "professional background, balanced studio lighting and realistic shadows."
    ),
    STYLE_LIFESTYLE: (
        "Create a realistic lifestyle product photograph in a suitable real-world "
        "setting. Keep the product clearly visible."
    ),
    STYLE_ADVERTISING: (
        "Create a premium commercial advertising photograph with attractive "
        "composition, professional lighting and suitable supporting props."
    ),
    STYLE_CLOSEUP: (
        "Create a high-quality close-up product photograph showing realistic "
        "texture, material and product details with sharp focus."
    ),
}


def build_image_prompt(generation, variation_number=1):
    sections = [
        "Create one polished, photorealistic e-commerce product photograph.",
        f"Product name: {generation.product_name or 'Not provided'}.",
    ]

    if generation.description:
        sections.append(f"Product description: {generation.description}")

    if generation.image_style == STYLE_CUSTOM:
        if not generation.custom_prompt.strip():
            raise ValueError("custom_prompt is required for CUSTOM style.")
        sections.append(f"Seller's requested style: {generation.custom_prompt.strip()}")
    else:
        sections.append(STYLE_PROMPTS.get(
            generation.image_style,
            STYLE_PROMPTS[STYLE_STUDIO],
        ))

    if generation.input_image_key:
        sections.append(
            "Treat the supplied reference photo as the source of truth. Preserve "
            "the product identity, packaging shape, brand name, logo, label, colors, "
            "printed text, quantity and visible design as closely as possible. "
            "Do not invent or rewrite packaging text. Change only the scene, "
            "background, lighting, composition and supporting props."
        )
    else:
        sections.append(
            "Create a plausible product visual from the supplied information. "
            "Do not invent certifications, ingredients, weights, claims or brand "
            "marks that were not provided."
        )

    sections.append(
        f"Generate variation {variation_number} with a distinct composition. "
        "Keep the product as the main subject. Do not add watermarks, captions, "
        "borders or unrelated text."
    )
    return "\n\n".join(sections)
