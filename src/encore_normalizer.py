import re
from typing import Protocol

from models import Card, CardLocale


class Translator(Protocol):
    def translate(self, text: str, **kwargs: object) -> str | None: ...


class EncoreDecksNormalizer:
    """Normalize Encore Decks text, translating incomplete English data."""

    _JAPANESE_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
    _CONTINUATION_RE = re.compile(r"^\w+\)")

    def __init__(self, translator: Translator) -> None:
        self._translator = translator

    def get_abilities(self, card: Card) -> list[str]:
        native = self._native_locale(card)
        english = card.locale.get("EN")

        native_abilities = self.normalize_abilities(native.ability)
        english_abilities = self.normalize_abilities(
            english.ability if english else []
        )
        has_complete_english = (
            bool(english_abilities)
            and len(english_abilities) >= len(native_abilities)
            and not any(
                self.contains_japanese(line) for line in english_abilities
            )
        )

        if has_complete_english:
            return english_abilities

        source_abilities = native_abilities or english_abilities
        return [self._translate_if_needed(line) for line in source_abilities]

    @classmethod
    def normalize_abilities(cls, abilities: list[str]) -> list[str]:
        normalized: list[str] = []
        for ability in abilities:
            ability = ability.strip()
            if not ability or ability.startswith("*Note:"):
                continue
            if normalized and cls._CONTINUATION_RE.match(ability):
                normalized[-1] += f" {ability}"
            else:
                normalized.append(ability)
        return normalized

    @classmethod
    def contains_japanese(cls, text: str) -> bool:
        return cls._JAPANESE_RE.search(text) is not None

    @staticmethod
    def _native_locale(card: Card) -> CardLocale:
        for key in ("NP", card.lang, "JP"):
            if locale := card.locale.get(key):
                return locale
        if card.locale:
            return next(iter(card.locale.values()))
        raise ValueError(f"Card {card.card_code} has no locale data")

    def _translate_if_needed(self, text: str) -> str:
        if not self.contains_japanese(text):
            return text
        translated = self._translator.translate(text)
        if not translated:
            raise ValueError(f"Translator returned no text for {text!r}")
        return translated
