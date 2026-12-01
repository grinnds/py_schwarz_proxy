from card_renderers.common import (
    DEFAULT_TEXT_SIZE,
    EnglishCardText,
    render_ability_panel,
)


def render_character_card(
    image_bytes: bytes,
    text: EnglishCardText,
    *,
    text_size: float = DEFAULT_TEXT_SIZE,
) -> bytes:
    """Render abilities without covering the character's card-number strip."""
    return render_ability_panel(
        image_bytes,
        text,
        panel_bottom_ratio=0.87,
        text_size=text_size,
    )
