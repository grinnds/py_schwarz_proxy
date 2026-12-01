from pathlib import Path, PurePosixPath

from niquests import Session

from models import Card, DeckResponse

DEFAULT_PROXY_URL = "http://127.0.0.1:2080"


class EncoreClient:
    """Cached access to the Encore Decks API and image server."""

    def __init__(
        self,
        cache_dir: str | Path = "cache",
        proxy_url: str = DEFAULT_PROXY_URL,
    ) -> None:
        self._session = Session(proxies={"all": proxy_url})
        self._cache_dir = Path(cache_dir)

    def get_deck(self, deck_id: str) -> DeckResponse:
        cache_path = self._deck_cache_path(deck_id)
        if cache_path.is_file():
            return DeckResponse.model_validate_json(cache_path.read_bytes())

        response = self._session.get(f"https://www.encoredecks.com/api/deck/{deck_id}")
        _ = response.raise_for_status()
        response_json = response.content or b""
        deck = DeckResponse.model_validate_json(response_json)

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(response_json)
        return deck

    def get_image(self, card: Card) -> bytes:
        cache_path = self._image_cache_path(card.image_path)
        if cache_path.is_file():
            return cache_path.read_bytes()

        response = self._session.get(
            f"https://www.encoredecks.com/images/{card.image_path}"
        )
        _ = response.raise_for_status()
        image = response.content or b""

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(image)
        return image

    def _deck_cache_path(self, deck_id: str) -> Path:
        if not deck_id or PurePosixPath(deck_id).name != deck_id:
            raise ValueError(f"Invalid deck id: {deck_id!r}")
        return self._cache_dir / "decks" / f"{deck_id}.json"

    def _image_cache_path(self, image_path: str) -> Path:
        relative_path = PurePosixPath(image_path)
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError(f"Invalid image path: {image_path!r}")
        return self._cache_dir / "images" / Path(*relative_path.parts)
