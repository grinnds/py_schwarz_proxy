import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from client import EncoreClient  # noqa: E402
from models import Card, CardLocale  # noqa: E402
from rendering import (  # noqa: E402
    EnglishCardRenderer,
    EnglishCardText,
    render_character_card,
    render_climax_card,
    render_event_card,
    render_english_text,
)
from weiss_sim_client import WeissSimClient  # noqa: E402


class FakeResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        return None


class FakeSession:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.urls: list[str] = []

    def get(self, url: str) -> FakeResponse:
        self.urls.append(url)
        return self.response


class FakeTranslator:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def translate(self, text: str, **kwargs: object) -> str:
        self.texts.append(text)
        return f"English: {text}"


class EncoreClientCacheTests(unittest.TestCase):
    def test_deck_is_read_from_cache_after_first_request(self) -> None:
        response_json = json.dumps(
            {
                "description": "",
                "valid": True,
                "cards": [],
                "sets": [],
                "neo_fail": None,
                "private": False,
                "views": 0,
                "attributes": [],
                "triggers": [],
                "favoritecount": 0,
                "myfavorite": False,
                "name": "Test deck",
                "userid": {"_id": "user-id", "name": "Test user"},
                "deckid": "deck-id",
                "datemodified": "2026-11-13T00:00:00Z",
            }
        ).encode()

        with tempfile.TemporaryDirectory() as temp_dir:
            client = EncoreClient(cache_dir=temp_dir)
            session = FakeSession(FakeResponse(response_json))
            client._session = session  # type: ignore[assignment]

            first = client.get_deck("deck-id")
            second = client.get_deck("deck-id")

            self.assertEqual(first, second)
            self.assertEqual(len(session.urls), 1)
            self.assertEqual(
                (Path(temp_dir) / "decks" / "deck-id.json").read_bytes(),
                response_json,
            )

    def test_image_is_read_from_cache_after_first_request(self) -> None:
        image = b"GIF89a"
        card = Card.model_construct(image_path="JP/S109/006.gif")

        with tempfile.TemporaryDirectory() as temp_dir:
            client = EncoreClient(cache_dir=temp_dir)
            session = FakeSession(FakeResponse(image))
            client._session = session  # type: ignore[assignment]

            first = client.get_image(card)
            second = client.get_image(card)

            self.assertEqual(first, image)
            self.assertEqual(second, image)
            self.assertEqual(len(session.urls), 1)
            self.assertEqual(
                (Path(temp_dir) / "images" / "JP" / "S109" / "006.gif").read_bytes(),
                image,
            )

    def test_missing_english_text_is_translated_and_cached(self) -> None:
        card = Card.model_construct(
            database_id="card-id",
            card_code="TEST-001",
            image_path="JP/TEST/001.png",
            lang="JP",
            locale={
                "EN": CardLocale(
                    attributes=[],
                    ability=["【永】日本語の能力"],
                    flavor=None,
                    name=None,
                ),
                "NP": CardLocale(
                    attributes=[],
                    ability=["【永】日本語の能力"],
                    flavor=None,
                    name="日本語の名前",
                ),
            },
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            translator = FakeTranslator()
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=translator,
                weiss_sim_client=WeissSimClient(cache_dir=temp_dir),
            )

            with self.assertLogs("rendering", level="WARNING"):
                first = renderer.get_english_text(card)
            second = renderer.get_english_text(card)

            self.assertEqual(first, second)
            self.assertEqual(len(translator.texts), 1)
            self.assertTrue(first.abilities[0].startswith("English:"))
            self.assertTrue(
                (Path(temp_dir) / "translations" / "card-id.json").is_file()
            )

    def test_english_card_is_cached_as_png_without_rendering(self) -> None:
        card = Card.model_construct(
            database_id="english-card-id",
            card_code="TEST-E001",
            image_path="EN/TEST/E001.gif",
            lang="EN",
            card_type="EV",
        )
        source_buffer = io.BytesIO()
        Image.new("RGB", (2, 2), (10, 20, 30)).save(
            source_buffer,
            format="GIF",
        )
        source_image = source_buffer.getvalue()

        with tempfile.TemporaryDirectory() as temp_dir:
            translator = FakeTranslator()
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=translator,
            )

            rendered = renderer.render(card, source_image)
            cache_path = renderer._image_cache_path(card.image_path)

            self.assertTrue(rendered.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(cache_path.suffix, ".png")
            self.assertEqual(cache_path.read_bytes(), rendered)
            self.assertEqual(translator.texts, [])
            self.assertFalse(
                (Path(temp_dir) / "translations" / "english-card-id.json").exists()
            )

    def test_english_climax_rotation_preserves_pixels_and_is_cached(self) -> None:
        for height, width in ((100, 160), (160, 100), (100, 100)):
            with (
                self.subTest(height=height, width=width),
                tempfile.TemporaryDirectory() as temp_dir,
            ):
                card = Card.model_construct(
                    image_path="EN/TEST/E001.png", lang="EN", card_type="CX"
                )
                source = np.arange(height * width * 3, dtype=np.uint8).reshape(
                    height, width, 3
                )
                encoded, source_png = cv2.imencode(".png", source)
                self.assertTrue(encoded)
                translator = FakeTranslator()
                renderer = EnglishCardRenderer(
                    cache_dir=temp_dir, translator=translator
                )

                rendered_png = renderer.render(card, source_png.tobytes())
                rendered = cv2.imdecode(
                    np.frombuffer(rendered_png, dtype=np.uint8), cv2.IMREAD_COLOR
                )
                expected = (
                    cv2.rotate(source, cv2.ROTATE_90_CLOCKWISE)
                    if width > height else source
                )
                np.testing.assert_array_equal(rendered, expected)
                self.assertEqual(translator.texts, [])
                self.assertFalse((Path(temp_dir) / "translations").exists())
                self.assertEqual(
                    renderer._image_cache_path(card.image_path).read_bytes(),
                    rendered_png,
                )
                self.assertEqual(renderer.render(card, b"unused source"), rendered_png)

    def test_english_climax_does_not_reuse_cache_from_before_rotation(self) -> None:
        card = Card.model_construct(
            image_path="EN/TEST/E001.png", lang="EN", card_type="CX"
        )
        source = np.full((100, 160, 3), 120, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)
        with tempfile.TemporaryDirectory() as temp_dir:
            old_cache = (
                Path(temp_dir) / "english_images" / "text-0.52-source-sans-v5"
                / card.image_path
            )
            old_cache.parent.mkdir(parents=True)
            old_cache.write_bytes(source_png.tobytes())
            renderer = EnglishCardRenderer(cache_dir=temp_dir)

            rendered_png = renderer.render(card, source_png.tobytes())
            rendered = cv2.imdecode(
                np.frombuffer(rendered_png, dtype=np.uint8), cv2.IMREAD_COLOR
            )
            self.assertEqual(rendered.shape, (160, 100, 3))
            self.assertNotEqual(renderer._image_cache_path(card.image_path), old_cache)

    def test_english_landscape_event_is_not_rotated(self) -> None:
        card = Card.model_construct(
            image_path="EN/TEST/E001.png", lang="EN", card_type="EV"
        )
        source = np.full((100, 160, 3), 120, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)
        with tempfile.TemporaryDirectory() as temp_dir:
            renderer = EnglishCardRenderer(cache_dir=temp_dir)
            rendered_png = renderer.render(card, source_png.tobytes())
            rendered = cv2.imdecode(
                np.frombuffer(rendered_png, dtype=np.uint8), cv2.IMREAD_COLOR
            )
            np.testing.assert_array_equal(rendered, source)

    def test_english_text_is_drawn_on_image(self) -> None:
        source = np.full((300, 420, 3), 160, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_climax_card(
            source_png.tobytes(),
            EnglishCardText(
                abilities=["AUTO - This is a translated ability."],
            ),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        self.assertEqual(rendered.shape, (420, 300, 3))
        rotated_source = cv2.rotate(source, cv2.ROTATE_90_CLOCKWISE)
        self.assertFalse(np.array_equal(rendered, rotated_source))

    def test_ability_panel_is_fully_opaque(self) -> None:
        source = np.full((300, 420, 3), 160, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_climax_card(
            source_png.tobytes(),
            EnglishCardText(abilities=["AUTO - Translated ability."]),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        self.assertTrue(np.any(np.all(rendered == 255, axis=2)))

    def test_climax_panel_covers_landscape_rules_area(self) -> None:
        source = np.full((300, 420, 3), 160, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_climax_card(
            source_png.tobytes(),
            EnglishCardText(abilities=["CONT - Translated ability."]),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        rules_area_column = int(source.shape[0] * 0.07)
        white_pixels = np.all(
            rendered[:, rules_area_column] == 255,
            axis=1,
        )
        self.assertGreater(np.count_nonzero(white_pixels), 100)

    def test_climax_panel_does_not_cover_name_area(self) -> None:
        source = np.full((300, 420, 3), 160, dtype=np.uint8)
        name_area_pixel = (10, 20, 30)
        source[270, 350] = name_area_pixel
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_climax_card(
            source_png.tobytes(),
            EnglishCardText(abilities=["CONT - Translated ability."]),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        rotated_pixel = rendered[350, source.shape[0] - 1 - 270]
        np.testing.assert_array_equal(rotated_pixel, name_area_pixel)

    def test_climax_card_is_rotated_clockwise_to_portrait(self) -> None:
        source = np.zeros((100, 160, 3), dtype=np.uint8)
        source[:50, :80] = (10, 20, 30)
        source[:50, 80:] = (40, 50, 60)
        source[50:, :80] = (70, 80, 90)
        source[50:, 80:] = (100, 110, 120)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_climax_card(
            source_png.tobytes(),
            EnglishCardText(abilities=[]),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        expected = cv2.rotate(source, cv2.ROTATE_90_CLOCKWISE)
        np.testing.assert_array_equal(rendered, expected)

    def test_separate_abilities_have_additional_spacing(self) -> None:
        from card_renderers.common import _body_font, _layout_text

        font = _body_font(0.4)
        layout = _layout_text(
            [["- First ability."], ["- Second ability."]],
            font,
        )

        baseline_gap = layout.lines[1].baseline - layout.lines[0].baseline
        self.assertEqual(
            baseline_gap,
            layout.line_advance + layout.ability_gap,
        )
        self.assertEqual(layout.vertical_padding, 2)

    def test_rendered_text_size_can_be_changed(self) -> None:
        source = np.full((557, 400, 3), 160, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)
        text = EnglishCardText(abilities=["AUTO - Translated ability."])

        small = render_character_card(
            source_png.tobytes(),
            text,
            text_size=0.3,
        )
        large = render_character_card(
            source_png.tobytes(),
            text,
            text_size=0.7,
        )

        self.assertNotEqual(small, large)

    def test_text_size_is_part_of_rendered_image_cache_path(self) -> None:
        card = Card.model_construct(image_path="JP/TEST/001.png")

        small = EnglishCardRenderer(cache_dir="cache", text_size=0.3)
        large = EnglishCardRenderer(cache_dir="cache", text_size=0.7)

        self.assertNotEqual(
            small._image_cache_path(card.image_path),
            large._image_cache_path(card.image_path),
        )

    def test_render_style_is_part_of_rendered_image_cache_path(self) -> None:
        card = Card.model_construct(image_path="JP/TEST/001.png")
        renderer = EnglishCardRenderer(cache_dir="cache", text_size=0.4)

        self.assertIn(
            "source-sans-v6",
            str(renderer._image_cache_path(card.image_path)),
        )

    def test_text_size_must_be_in_supported_range(self) -> None:
        with self.assertRaisesRegex(ValueError, "greater than 0 and at most 2"):
            EnglishCardRenderer(text_size=0)
        with self.assertRaisesRegex(ValueError, "greater than 0 and at most 2"):
            EnglishCardRenderer(text_size=2.1)

    def test_character_card_number_strip_is_not_covered(self) -> None:
        source = np.full((557, 400, 3), 160, dtype=np.uint8)
        card_number_strip_top = int(source.shape[0] * 0.88)
        source[card_number_strip_top:, :] = (20, 80, 140)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_character_card(
            source_png.tobytes(),
            EnglishCardText(abilities=["AUTO - This is a translated ability."]),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        np.testing.assert_array_equal(
            rendered[card_number_strip_top:, :],
            source[card_number_strip_top:, :],
        )

    def test_event_panel_covers_rules_box_without_covering_number_strip(self) -> None:
        source = np.full((557, 400, 3), 160, dtype=np.uint8)
        card_number_strip_top = int(source.shape[0] * 0.91)
        source[card_number_strip_top:, :] = (20, 80, 140)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_event_card(
            source_png.tobytes(),
            EnglishCardText(abilities=["Choose 1 character and return it."]),
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        self.assertTrue(np.any(np.all(rendered == 255, axis=2)))
        panel_row = int(source.shape[0] * 0.89)
        np.testing.assert_array_equal(
            rendered[panel_row, int(source.shape[1] * 0.03)],
            source[panel_row, int(source.shape[1] * 0.03)],
        )
        np.testing.assert_array_equal(
            rendered[panel_row, int(source.shape[1] * 0.97)],
            source[panel_row, int(source.shape[1] * 0.97)],
        )
        np.testing.assert_array_equal(
            rendered[card_number_strip_top:, :],
            source[card_number_strip_top:, :],
        )

    def test_card_type_dispatch_supports_event_cards(self) -> None:
        source = np.full((557, 400, 3), 160, dtype=np.uint8)
        encoded, source_png = cv2.imencode(".png", source)
        self.assertTrue(encoded)

        rendered_png = render_english_text(
            source_png.tobytes(),
            EnglishCardText(abilities=["Choose 1 character and return it."]),
            card_type="EV",
        )
        rendered = cv2.imdecode(
            np.frombuffer(rendered_png, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )

        self.assertIsNotNone(rendered)
        self.assertFalse(np.array_equal(rendered, source))


if __name__ == "__main__":
    unittest.main()
