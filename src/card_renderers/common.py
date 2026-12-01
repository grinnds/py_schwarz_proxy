import unicodedata
from dataclasses import dataclass
from math import ceil, isfinite
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEFAULT_TEXT_SIZE = 0.52
MIN_TEXT_SIZE = 0.12
MAX_TEXT_SIZE = 2.0
RENDER_STYLE_VERSION = "source-sans-v6"
FONT_SIZE_FACTOR = 32
LINE_HEIGHT_FACTOR = 1.12
ABILITY_GAP_FACTOR = 0.18
FONT_PATH = Path(__file__).parent / "fonts" / "SourceSans3-Medium.ttf"


@dataclass(frozen=True)
class EnglishCardText:
    abilities: list[str]


@dataclass(frozen=True)
class _PositionedLine:
    text: str
    baseline: int


@dataclass(frozen=True)
class _TextLayout:
    lines: list[_PositionedLine]
    top: int
    bottom: int
    line_advance: int
    ability_gap: int
    vertical_padding: int

    @property
    def height(self) -> int:
        return self.bottom - self.top


def convert_to_png(
    image_bytes: bytes, *, rotate_to_portrait: bool = False
) -> bytes:
    encoded_image = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(encoded_image, cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError("Downloaded card image could not be decoded")
    if rotate_to_portrait and image.shape[1] > image.shape[0]:
        image = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    return _encode_png(image)


def render_ability_panel(
    image_bytes: bytes,
    text: EnglishCardText,
    *,
    panel_bottom_ratio: float,
    panel_left_ratio: float | None = None,
    panel_right_ratio: float = 1.0,
    text_size: float = DEFAULT_TEXT_SIZE,
) -> bytes:
    text_size = validate_text_size(text_size)

    encoded_image = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(encoded_image, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Downloaded card image could not be decoded")

    height, width = image.shape[:2]
    margin = max(8, width // 45)
    panel_bottom = int(height * panel_bottom_ratio)
    panel_left = (
        margin
        if panel_left_ratio is None
        else max(margin, int(width * panel_left_ratio))
    )
    panel_right = min(width - margin, int(width * panel_right_ratio))
    panel_width = panel_right - panel_left - 2 * margin
    border_thickness = max(1, width // 300)

    if panel_width <= 0:
        raise ValueError("Panel width must be greater than 0")

    abilities = [_ascii_text(f"- {ability}") for ability in text.abilities]

    selected_scale = min(text_size, MIN_TEXT_SIZE)
    selected_font = _body_font(selected_scale)
    selected_layout = _TextLayout([], 0, 0, 1, 1, 1)
    for body_scale in _text_size_candidates(text_size):
        font = _body_font(body_scale)
        wrapped_abilities = _wrap_paragraphs(
            abilities,
            panel_width,
            font,
        )
        layout = _layout_text(wrapped_abilities, font)
        required_height = layout.height + 2 * (
            border_thickness + layout.vertical_padding
        )
        if required_height <= int(height * 0.55):
            selected_scale = body_scale
            selected_font = font
            selected_layout = layout
            break
    else:
        selected_font = _body_font(selected_scale)
        wrapped_abilities = _wrap_paragraphs(
            abilities,
            panel_width,
            selected_font,
        )
        selected_layout = _layout_text(wrapped_abilities, selected_font)

    if not selected_layout.lines:
        return _encode_png(image)

    panel_inset = border_thickness + selected_layout.vertical_padding
    panel_height = selected_layout.height + 2 * panel_inset
    panel_top = max(0, panel_bottom - panel_height)
    cv2.rectangle(
        image,
        (panel_left, panel_top),
        (panel_right, panel_bottom),
        (255, 255, 255),
        thickness=-1,
    )
    cv2.rectangle(
        image,
        (panel_left, panel_top),
        (panel_right, panel_bottom),
        (25, 25, 25),
        thickness=border_thickness,
    )

    x = panel_left + margin
    baseline_offset = panel_top + panel_inset - selected_layout.top
    pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_image)
    for line in selected_layout.lines:
        draw.text(
            (x, baseline_offset + line.baseline),
            line.text,
            font=selected_font,
            fill=(10, 10, 10),
            anchor="ls",
        )
    image = cv2.cvtColor(np.asarray(pil_image), cv2.COLOR_RGB2BGR)

    return _encode_png(image)


def _encode_png(image: np.ndarray) -> bytes:
    encoded, output = cv2.imencode(".png", image)
    if not encoded:
        raise ValueError("Rendered card image could not be encoded")
    return output.tobytes()


def _text_size_candidates(preferred_size: float) -> list[float]:
    """Return the preferred size followed by smaller fallbacks for long text."""
    candidates = [preferred_size]
    size = preferred_size
    while size > MIN_TEXT_SIZE:
        size = max(MIN_TEXT_SIZE, size - 0.04)
        if size < candidates[-1]:
            candidates.append(size)
    return candidates


def validate_text_size(text_size: float) -> float:
    if (
        not isinstance(text_size, (int, float))
        or not isfinite(text_size)
        or not 0 < text_size <= MAX_TEXT_SIZE
    ):
        raise ValueError(
            f"text_size must be greater than 0 and at most {MAX_TEXT_SIZE:g}"
        )
    return float(text_size)


def _ascii_text(text: str) -> str:
    replacements = str.maketrans(
        {
            "—": "-",
            "–": "-",
            "’": "'",
            "“": '"',
            "”": '"',
            "【": "[",
            "】": "]",
            "《": "<",
            "》": ">",
            "［": "[",
            "］": "]",
            "（": "(",
            "）": ")",
            "。": ".",
            "、": ", ",
            "　": " ",
        }
    )
    normalized = unicodedata.normalize("NFKD", text.translate(replacements))
    return normalized.encode("ascii", errors="replace").decode("ascii")


def _wrap_paragraphs(
    paragraphs: list[str],
    max_width: int,
    font: ImageFont.FreeTypeFont,
) -> list[list[str]]:
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    wrapped_paragraphs: list[list[str]] = []
    for paragraph in paragraphs:
        words = paragraph.split()
        if not words:
            continue
        lines: list[str] = []
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            width = measure.textlength(candidate, font=font)
            if width <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
        wrapped_paragraphs.append(lines)
    return wrapped_paragraphs


def _body_font(scale: float) -> ImageFont.FreeTypeFont:
    font_size = max(1, round(scale * FONT_SIZE_FACTOR))
    return ImageFont.truetype(FONT_PATH, font_size)


def _layout_text(
    wrapped_abilities: list[list[str]],
    font: ImageFont.FreeTypeFont,
) -> _TextLayout:
    line_advance = max(1, ceil(font.size * LINE_HEIGHT_FACTOR))
    ability_gap = max(1, round(font.size * ABILITY_GAP_FACTOR))
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    sample_bounds = measure.textbbox(
        (0, 0),
        "Ag",
        font=font,
        anchor="ls",
    )
    sample_height = sample_bounds[3] - sample_bounds[1]
    interline_space = max(0, line_advance - sample_height)
    vertical_padding = max(1, ceil(interline_space / 2))
    lines: list[_PositionedLine] = []
    baseline = 0

    for ability_index, ability_lines in enumerate(wrapped_abilities):
        if ability_index:
            baseline += line_advance + ability_gap
        for line_index, line in enumerate(ability_lines):
            if line_index:
                baseline += line_advance
            lines.append(_PositionedLine(line, baseline))

    if not lines:
        return _TextLayout(
            [],
            0,
            0,
            line_advance,
            ability_gap,
            vertical_padding,
        )

    bounds = [
        measure.textbbox(
            (0, line.baseline),
            line.text,
            font=font,
            anchor="ls",
        )
        for line in lines
    ]
    top = min(bound[1] for bound in bounds)
    bottom = max(bound[3] for bound in bounds)
    return _TextLayout(
        lines,
        top,
        bottom,
        line_advance,
        ability_gap,
        vertical_padding,
    )
