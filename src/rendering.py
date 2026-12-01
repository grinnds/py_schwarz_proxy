import hashlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
from typing import Protocol

from deep_translator import GoogleTranslator, MyMemoryTranslator
from deep_translator.exceptions import (
    BaseError,
    RequestError,
    TooManyRequests,
)

from card_renderers import (
    DEFAULT_TEXT_SIZE,
    RENDER_STYLE_VERSION,
    EnglishCardText,
    convert_to_png,
    render_character_card,
    render_climax_card,
    render_event_card,
    render_english_text,
    validate_text_size,
)
from encore_normalizer import EncoreDecksNormalizer
from models import Card
from weiss_sim_client import WeissSimClient, WeissSimError

DEFAULT_PROXY_URL = "http://127.0.0.1:2080"
logger = logging.getLogger(__name__)


class Translator(Protocol):
    def translate(self, text: str, **kwargs: object) -> str | None: ...


class WeissTranslationClient(Protocol):
    def get_abilities(self, card_code: str) -> list[str] | None: ...


class FallbackTranslator:
    def __init__(self, translators: list[Translator]) -> None:
        if not translators:
            raise ValueError("At least one translator is required")
        self._translators = translators
        self._preferred_index = 0

    def translate(self, text: str, **kwargs: object) -> str:
        last_error: Exception | None = None
        for index in range(self._preferred_index, len(self._translators)):
            try:
                translated = self._translators[index].translate(text, **kwargs)
                if translated:
                    self._preferred_index = index
                    return translated
            except (BaseError, RequestError, TooManyRequests) as error:
                last_error = error

        raise RuntimeError(f"Could not translate {text!r}") from last_error


class EnglishCardRenderer:
    """Translates, renders, and caches English card images."""

    def __init__(
        self,
        cache_dir: str | Path = "cache",
        proxy_url: str = DEFAULT_PROXY_URL,
        translator: Translator | None = None,
        weiss_sim_client: WeissTranslationClient | None = None,
        text_size: float = DEFAULT_TEXT_SIZE,
    ) -> None:
        self._text_size = validate_text_size(text_size)
        self._cache_dir = Path(cache_dir)
        self._translator = translator or self._default_translator(proxy_url)
        self._encore_normalizer = EncoreDecksNormalizer(self._translator)
        self._weiss_sim_client = weiss_sim_client or WeissSimClient(
            cache_dir=cache_dir,
            token=os.environ.get("WEISS_SIM_GITHUB_TOKEN"),
        )
        self._weiss_attempted: set[str] = set()
        self._weiss_error_reported = False

    def get_english_text(self, card: Card) -> EnglishCardText:
        cache_path = self._translation_cache_path(card.database_id)
        cached: dict[str, object] | None = None
        if cache_path.is_file():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))

        if card.database_id not in self._weiss_attempted:
            self._weiss_attempted.add(card.database_id)
            try:
                abilities = self._weiss_sim_client.get_abilities(card.card_code)
            except WeissSimError as error:
                if not self._weiss_error_reported:
                    logger.warning(
                        "Weiss Simulator unavailable: %s. "
                        "Using cached translations or Encore Decks text.",
                        error,
                    )
                    self._weiss_error_reported = True
                abilities = None
            else:
                if not abilities:
                    logger.info(
                        "No Weiss Simulator text for %s; using Encore Decks",
                        card.card_code,
                    )
                    if cached is not None and cached.get("source") == "weiss_sim":
                        cached = None
            if abilities:
                text = EnglishCardText(abilities=abilities)
                self._cache_translation(cache_path, text, source="weiss_sim")
                logger.info("Using Weiss Simulator text for %s", card.card_code)
                return text

        if cached is not None:
            return EnglishCardText(abilities=cached["abilities"])

        text = EnglishCardText(
            abilities=self._encore_normalizer.get_abilities(card)
        )
        self._cache_translation(cache_path, text, source="encoredecks")
        return text

    @staticmethod
    def _cache_translation(
        cache_path: Path,
        text: EnglishCardText,
        *,
        source: str,
    ) -> None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(
                {"source": source, "abilities": text.abilities},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def render(
        self,
        card: Card,
        source_image: bytes,
        *,
        force: bool = False,
    ) -> bytes:
        is_english = card.lang == "EN"
        cache_path = self._image_cache_path(card.image_path)
        text = None if is_english else self.get_english_text(card)
        text_hash = (
            hashlib.sha256(
                json.dumps(text.abilities, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            if text is not None
            else None
        )
        text_hash_path = cache_path.with_suffix(".text-sha256")
        cached_text_matches = is_english or (
            text_hash_path.is_file()
            and text_hash_path.read_text(encoding="utf-8") == text_hash
        )
        if cache_path.is_file() and cached_text_matches and not force:
            return cache_path.read_bytes()

        if is_english:
            image = convert_to_png(
                source_image, rotate_to_portrait=card.card_type == "CX"
            )
        else:
            assert text is not None
            image = render_english_text(
                source_image,
                text,
                card_type=card.card_type,
                text_size=self._text_size,
            )
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(image)
        if text_hash is not None:
            text_hash_path.write_text(text_hash, encoding="utf-8")
        return image

    def _image_cache_path(self, image_path: str) -> Path:
        relative_path = PurePosixPath(image_path)
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError(f"Invalid image path: {image_path!r}")
        relative_path = relative_path.with_suffix(".png")
        size_directory = (
            f"text-{self._text_size:g}-{RENDER_STYLE_VERSION}"
        )
        return (
            self._cache_dir
            / "english_images"
            / size_directory
            / Path(*relative_path.parts)
        )

    def _translation_cache_path(self, database_id: str) -> Path:
        if not database_id or PurePosixPath(database_id).name != database_id:
            raise ValueError(f"Invalid card database id: {database_id!r}")
        return self._cache_dir / "translations" / f"{database_id}.json"

    @staticmethod
    def _default_translator(proxy_url: str) -> FallbackTranslator:
        proxies = {"http": proxy_url, "https": proxy_url}
        return FallbackTranslator(
            [
                GoogleTranslator(
                    source="ja",
                    target="en",
                    proxies=proxies,
                ),
                MyMemoryTranslator(
                    source="japanese",
                    target="english",
                    proxies=proxies,
                ),
            ]
        )
