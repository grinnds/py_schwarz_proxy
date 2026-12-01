from card_renderers.common import (
    DEFAULT_TEXT_SIZE,
    EnglishCardText,
    convert_to_png,
    render_ability_panel,
)


def render_climax_card(
    image_bytes: bytes,
    text: EnglishCardText,
    *,
    text_size: float = DEFAULT_TEXT_SIZE,
) -> bytes:
    """Render a climax card, then rotate it clockwise to portrait."""
    rendered = render_ability_panel(
        image_bytes,
        text,
        panel_bottom_ratio=0.96,
        panel_right_ratio=0.37,
        text_size=text_size,
    )
    return convert_to_png(rendered, rotate_to_portrait=True)
