from card_renderers.common import (
    DEFAULT_TEXT_SIZE,
    EnglishCardText,
    render_ability_panel,
)


def render_event_card(
    image_bytes: bytes,
    text: EnglishCardText,
    *,
    text_size: float = DEFAULT_TEXT_SIZE,
) -> bytes:
    """Render abilities over an event card's printed rules box."""
    return render_ability_panel(
        image_bytes,
        text,
        panel_bottom_ratio=0.90,
        panel_left_ratio=0.045,
        panel_right_ratio=0.955,
        text_size=text_size,
    )
