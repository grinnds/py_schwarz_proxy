from typing import Protocol

from card_renderers.character import render_character_card
from card_renderers.climax import render_climax_card
from card_renderers.common import (
    DEFAULT_TEXT_SIZE,
    MAX_TEXT_SIZE,
    RENDER_STYLE_VERSION,
    EnglishCardText,
    convert_to_png,
    validate_text_size,
)
from card_renderers.event import render_event_card


class CardRenderer(Protocol):
    def __call__(
        self,
        image_bytes: bytes,
        text: EnglishCardText,
        *,
        text_size: float,
    ) -> bytes: ...


CARD_RENDERERS: dict[str, CardRenderer] = {
    "CH": render_character_card,
    "CX": render_climax_card,
    "EV": render_event_card,
}


def render_english_text(
    image_bytes: bytes,
    text: EnglishCardText,
    *,
    card_type: str,
    text_size: float = DEFAULT_TEXT_SIZE,
) -> bytes:
    try:
        renderer = CARD_RENDERERS[card_type]
    except KeyError as error:
        raise ValueError(f"Unsupported card type: {card_type!r}") from error
    return renderer(image_bytes, text, text_size=text_size)


__all__ = [
    "EnglishCardText",
    "DEFAULT_TEXT_SIZE",
    "MAX_TEXT_SIZE",
    "RENDER_STYLE_VERSION",
    "convert_to_png",
    "render_character_card",
    "render_climax_card",
    "render_event_card",
    "render_english_text",
    "validate_text_size",
]
