import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Protocol
from zipfile import BadZipFile, ZipFile

from githubkit import GitHub

from common_effects import CommonEffects

GITHUB_OWNER = "CCondeluci"
GITHUB_REPOSITORY = "weiss-sim-card-data"
GITHUB_MANIFEST_PATH = "metadata.manifest.json"
COMMON_EFFECTS_FILENAME = "CommonEffects_USER_REFERENCE.txt"
COMMON_EFFECTS_ARCHIVE_PATH = (
    f"Weiss Schwarz_Data/StreamingAssets/{COMMON_EFFECTS_FILENAME}"
)
logger = logging.getLogger(__name__)


class _GitHubResponse(Protocol):
    @property
    def content(self) -> bytes: ...

    def raise_for_status(self) -> None: ...


class _GitHubReposClient(Protocol):
    def get_content(
        self,
        owner: str,
        repo: str,
        path: str,
    ) -> _GitHubResponse: ...

    def get_latest_release(
        self, owner: str, repo: str, *, headers: dict[str, str]
    ) -> _GitHubResponse: ...

    def get_release_asset(
        self, owner: str, repo: str, asset_id: int, *, headers: dict[str, str]
    ) -> _GitHubResponse: ...


class _GitHubRestClient(Protocol):
    repos: _GitHubReposClient


class GitHubClient(Protocol):
    rest: _GitHubRestClient


class WeissSimError(RuntimeError):
    """Raised when Weiss Simulator translation data cannot be loaded."""


@dataclass(frozen=True)
class _EffectReference:
    expression: str


@dataclass(frozen=True)
class _CardData:
    code: str
    abilities: tuple[str | _EffectReference, ...]
    clone: str | None = None


@dataclass(frozen=True)
class _PackageMetadata:
    filename: str
    size: int
    sha256: str
    manifest: bytes


class WeissSimClient:
    """Cached access to Weiss Simulator translations stored on GitHub."""

    _CARD_HEADER_RE = re.compile(r"^(?:Character|Event|Climax):\s*(\S+)\s*$")
    _ENGLISH_MARKER_RE = re.compile(r"^([A-Z]*?)E(\d.*)$")
    _SPRITE_RE = re.compile(r'<sprite\s+name="([^"]+)"\s*/>')
    _FORMATTING_TAG_RE = re.compile(
        r"</?(?:b|i)>|</?color(?:=[^>]*)?>",
        flags=re.IGNORECASE,
    )
    _ESCAPED_LINE_BREAK_RE = re.compile(r"\\+n")

    def __init__(
        self,
        cache_dir: str | Path = "cache",
        token: str | None = None,
        github: GitHubClient | None = None,
    ) -> None:
        self._github = github or GitHub(token, accept_format="raw+json")
        self._cache_path = Path(cache_dir) / "weiss_sim" / "metadata.zip"
        self._manifest_path = self._cache_path.with_name(GITHUB_MANIFEST_PATH)
        self._cache_info_path = self._cache_path.with_name("cache_info.json")
        self._effects_path = self._cache_path.with_name(COMMON_EFFECTS_FILENAME)
        self._effects_info_path = self._cache_path.with_name(
            "common_effects_release.json"
        )
        self._common_effects: CommonEffects | None = None
        self._token = token
        self._cards: dict[str, _CardData] | None = None
        self._canonical_cards: dict[str, _CardData] | None = None
        self._load_error: WeissSimError | None = None

    def get_abilities(self, card_code: str) -> list[str] | None:
        self._ensure_loaded()
        assert self._cards is not None
        assert self._canonical_cards is not None

        normalized_code = self._normalize_code(card_code)
        card = self._canonical_cards.get(normalized_code)
        if card is None:
            card = self._cards.get(card_code.strip().upper())
        if card is None:
            return None

        abilities = self._resolve_abilities(card, seen=set())
        return list(abilities) if abilities else None

    def _ensure_loaded(self) -> None:
        if self._cards is not None:
            return
        if self._load_error is not None:
            raise self._load_error

        try:
            cards = self._load_cards()
        except WeissSimError as error:
            self._load_error = error
            raise
        except (BadZipFile, UnicodeDecodeError, OSError) as error:
            wrapped = WeissSimError("Invalid Weiss Simulator metadata package")
            self._load_error = wrapped
            raise wrapped from error

        self._cards = cards
        self._canonical_cards = self._build_canonical_index(cards)

    def _load_cards(self) -> dict[str, _CardData]:
        cached = self._cache_path.read_bytes() if self._cache_path.is_file() else None
        if not self._token:
            if cached is not None:
                logger.warning(
                    "WEISS_SIM_GITHUB_TOKEN is not set; using cached Weiss "
                    "Simulator data without checking for updates"
                )
                return self._parse_package(cached)
            raise WeissSimError(
                "WEISS_SIM_GITHUB_TOKEN is required to download translations"
            )

        try:
            metadata = self._get_package_metadata()
            if cached is not None and self._package_matches(cached, metadata):
                cards = self._parse_package(cached)
                self._save_cache_metadata(metadata, updated=False)
                return cards

            package = self._download_content(
                metadata.filename,
                description="Weiss Simulator translations",
            )
            if not self._package_matches(package, metadata):
                raise WeissSimError(
                    "Weiss Simulator package does not match its manifest"
                )
            cards = self._parse_package(package)
        except (WeissSimError, BadZipFile, UnicodeDecodeError) as error:
            if cached is not None:
                cards = self._parse_package(cached)
                logger.warning(
                    "Could not refresh Weiss Simulator data (%s); "
                    "using the cached package",
                    error,
                )
                return cards
            raise

        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_atomic(self._cache_path, package)
        self._save_cache_metadata(metadata, updated=True)
        logger.info("Updated cached Weiss Simulator data")
        return cards

    def _save_cache_metadata(
        self, metadata: _PackageMetadata, *, updated: bool
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        updated_at = datetime.fromtimestamp(
            self._cache_path.stat().st_mtime, timezone.utc
        ).isoformat()
        if not updated and self._cache_info_path.is_file():
            try:
                previous = json.loads(self._cache_info_path.read_bytes())
                if (
                    isinstance(previous, dict)
                    and previous.get("sha256") == metadata.sha256
                    and isinstance(previous.get("updated_at"), str)
                ):
                    updated_at = previous["updated_at"]
            except (ValueError, OSError):
                pass
        info = {
            "filename": metadata.filename,
            "size": metadata.size,
            "sha256": metadata.sha256,
            "updated_at": now if updated else updated_at,
            "checked_at": now,
        }
        self._write_atomic(self._manifest_path, metadata.manifest)
        self._write_atomic(
            self._cache_info_path,
            json.dumps(info, indent=2).encode("utf-8"),
        )

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
        temporary = path.with_name(f"{path.name}.tmp")
        temporary.write_bytes(data)
        temporary.replace(path)

    def _get_package_metadata(self) -> _PackageMetadata:
        manifest = self._download_content(
            GITHUB_MANIFEST_PATH,
            description="Weiss Simulator manifest",
        )
        try:
            payload = json.loads(manifest)
            package = payload["package"]
            filename = package["filename"]
            size = package["size"]
            sha256_value = package["sha256"]
            sha256 = sha256_value.lower() if isinstance(sha256_value, str) else ""
            is_valid = (
                payload["packageType"] == "full_data"
                and payload["rootDirectory"] == "Cards"
                and isinstance(filename, str)
                and bool(filename)
                and PurePosixPath(filename).name == filename
                and isinstance(size, int)
                and not isinstance(size, bool)
                and size > 0
                and isinstance(sha256, str)
                and re.fullmatch(r"[0-9a-f]{64}", sha256) is not None
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise WeissSimError("Invalid Weiss Simulator manifest") from error
        if not is_valid:
            raise WeissSimError("Invalid Weiss Simulator manifest")
        return _PackageMetadata(
            filename=filename, size=size, sha256=sha256, manifest=manifest
        )

    def _download_content(self, path: str, *, description: str) -> bytes:
        try:
            response = self._github.rest.repos.get_content(
                GITHUB_OWNER,
                GITHUB_REPOSITORY,
                path,
            )
            _ = response.raise_for_status()
        except Exception as error:
            response = getattr(error, "response", None)
            status = getattr(response, "status_code", None)
            detail = f" (HTTP {status})" if isinstance(status, int) else ""
            if status in (401, 403, 404):
                detail += (
                    "; check WEISS_SIM_GITHUB_TOKEN and read access to "
                    f"{GITHUB_OWNER}/{GITHUB_REPOSITORY}"
                )
            raise WeissSimError(f"Could not download {description}{detail}") from error
        content = response.content or b""
        if not content:
            raise WeissSimError(f"{description} is empty")
        return content

    def _get_common_effects(self) -> CommonEffects:
        if self._common_effects is not None:
            return self._common_effects

        cached: bytes | None = None
        self._common_effects = CommonEffects()
        try:
            if self._effects_path.is_file():
                cached = self._effects_path.read_bytes()
                self._common_effects = CommonEffects.parse(
                    self._decode_card_data(cached)
                )
        except (ValueError, UnicodeDecodeError, OSError) as error:
            cached = None
            logger.warning("Invalid cached common effects reference: %s", error)
        if not self._token:
            return self._common_effects

        try:
            response = self._github.rest.repos.get_latest_release(
                GITHUB_OWNER,
                GITHUB_REPOSITORY,
                headers={"Accept": "application/vnd.github+json"},
            )
            response.raise_for_status()
            release = json.loads(response.content)
            assets = [
                asset
                for asset in release["assets"]
                if asset["name"].startswith("Weiss-Sim-")
                and asset["name"].endswith(".zip")
            ]
            if len(assets) != 1:
                raise ValueError("Expected one simulator ZIP in the latest release")
            asset = assets[0]
            if (
                type(asset["id"]) is not int
                or asset["id"] <= 0
                or type(asset["size"]) is not int
                or asset["size"] <= 0
            ):
                raise ValueError("Invalid simulator release asset")
            if cached is not None and self._effects_info_path.is_file():
                try:
                    previous = json.loads(self._effects_info_path.read_bytes())
                    if (
                        previous.get("asset_id") == asset["id"]
                        and previous.get("sha256") == hashlib.sha256(cached).hexdigest()
                    ):
                        return self._common_effects
                except (ValueError, AttributeError):
                    pass

            logger.info("Downloading common effects from Sim %s", release["tag_name"])
            response = self._github.rest.repos.get_release_asset(
                GITHUB_OWNER,
                GITHUB_REPOSITORY,
                asset["id"],
                headers={"Accept": "application/octet-stream"},
            )
            response.raise_for_status()
            package = response.content
            if len(package) != asset["size"]:
                raise ValueError("Simulator ZIP size does not match the release")
            with ZipFile(BytesIO(package)) as archive:
                entries = [
                    entry
                    for entry in archive.infolist()
                    if not entry.is_dir()
                    and (
                        entry.filename == COMMON_EFFECTS_ARCHIVE_PATH
                        or entry.filename.endswith("/" + COMMON_EFFECTS_ARCHIVE_PATH)
                    )
                ]
                if len(entries) != 1:
                    raise ValueError("Simulator ZIP has no unique common effects file")
                data = archive.read(entries[0])
            effects = CommonEffects.parse(self._decode_card_data(data))
            self._effects_path.parent.mkdir(parents=True, exist_ok=True)
            self._write_atomic(self._effects_path, data)
            self._write_atomic(
                self._effects_info_path,
                json.dumps(
                    {
                        "asset_id": asset["id"],
                        "release": release["tag_name"],
                        "sha256": hashlib.sha256(data).hexdigest(),
                    },
                    indent=2,
                ).encode("utf-8"),
            )
            self._common_effects = effects
        except Exception as error:
            # Reference failures must not disable cards with explicit text.
            logger.warning(
                "Could not refresh common effects (%s); using %s",
                error,
                "cached definitions" if cached is not None else "Encore fallback",
            )
        return self._common_effects

    @staticmethod
    def _package_matches(package: bytes, metadata: _PackageMetadata) -> bool:
        return (
            len(package) == metadata.size
            and hashlib.sha256(package).hexdigest() == metadata.sha256
        )

    @classmethod
    def _parse_package(cls, package: bytes) -> dict[str, _CardData]:
        cards: dict[str, _CardData] = {}
        with ZipFile(BytesIO(package)) as archive:
            card_files = [
                info
                for info in archive.infolist()
                if not info.is_dir() and info.filename.endswith("/CardData.txt")
            ]
            if not card_files:
                raise WeissSimError("Weiss Simulator package has no CardData.txt files")
            for info in card_files:
                text = cls._decode_card_data(archive.read(info))
                cards.update(cls._parse_card_data(text))
        if not cards:
            raise WeissSimError("Weiss Simulator package has no readable cards")
        return cards

    @staticmethod
    def _decode_card_data(data: bytes) -> str:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return data.decode("utf-16")
        return data.decode("utf-8-sig")

    @classmethod
    def _parse_card_data(cls, text: str) -> dict[str, _CardData]:
        cards: dict[str, _CardData] = {}
        code: str | None = None
        abilities: list[str | _EffectReference] = []
        clone: str | None = None
        depth = 0

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if match := cls._CARD_HEADER_RE.match(line):
                code = match.group(1).upper()
                abilities = []
                clone = None
                depth = 0
                continue
            if code is None:
                continue
            if line == "{":
                depth += 1
                continue
            if line == "}":
                depth = max(0, depth - 1)
                continue
            if depth:
                continue
            if line == "EndCard":
                cards[code] = _CardData(
                    code=code,
                    abilities=tuple(abilities),
                    clone=clone,
                )
                code = None
                continue
            display_text: str | None = None
            if line.startswith("Text "):
                display_text = line.removeprefix("Text ")
            elif line.startswith("Text:"):
                display_text = line.removeprefix("Text:")
            elif line.startswith("Clone "):
                clone = line.removeprefix("Clone ").strip().upper()
            elif line.startswith("*"):
                abilities.append(_EffectReference(line))
            elif line.startswith("Backup"):
                display_text = line
            if display_text is not None:
                normalized = cls._normalize_text(display_text)
                if normalized:
                    abilities.append(normalized)

        return cards

    @classmethod
    def _normalize_text(cls, text: str) -> str:
        def replace_sprite(match: re.Match[str]) -> str:
            name = match.group(1)
            if cost := re.fullmatch(r"(\d+)cost", name, flags=re.IGNORECASE):
                return f"({cost.group(1)})"
            if duration := re.fullmatch(
                r"(\d+)(turn|game)",
                name,
                flags=re.IGNORECASE,
            ):
                return f"{duration.group(1)} {duration.group(2).upper()}"
            for prefix in ("mini_", "ss_"):
                if name.lower().startswith(prefix):
                    name = name[len(prefix) :]
                    break
            replacements = {
                "backup": "COUNTER",
                "rest": "REST",
                "reverse": "REVERSE",
                "stand": "STAND",
            }
            return replacements.get(
                name.lower(),
                name.replace("_", " ").upper(),
            )

        text = cls._ESCAPED_LINE_BREAK_RE.sub(" ", text)
        text = cls._SPRITE_RE.sub(replace_sprite, text)
        text = cls._FORMATTING_TAG_RE.sub("", text)
        return " ".join(text.split())

    @classmethod
    def _build_canonical_index(
        cls,
        cards: dict[str, _CardData],
    ) -> dict[str, _CardData]:
        canonical: dict[str, _CardData] = {}
        for card in cards.values():
            key = cls._normalize_code(card.code)
            current = canonical.get(key)
            if current is None or cls._is_english_code(card.code):
                canonical[key] = card
        return canonical

    def _resolve_abilities(
        self,
        card: _CardData,
        seen: set[str],
    ) -> tuple[str, ...]:
        if card.code in seen:
            raise WeissSimError(f"Clone cycle found at {card.code}")
        if card.abilities:
            abilities: list[str] = []
            unresolved: list[str] = []
            for ability in card.abilities:
                if isinstance(ability, str):
                    abilities.append(ability)
                    continue
                texts = self._get_common_effects().resolve(ability.expression)
                if texts is None:
                    unresolved.append(ability.expression)
                else:
                    abilities.extend(self._normalize_text(text) for text in texts)
            if unresolved:
                logger.warning(
                    "Incomplete Weiss Simulator text for %s; unresolved predefined "
                    "abilities: %s. Using Encore Decks text.",
                    card.code,
                    ", ".join(unresolved),
                )
                return ()
            return tuple(abilities)
        if not card.clone:
            return ()

        seen.add(card.code)
        assert self._cards is not None
        assert self._canonical_cards is not None
        target = self._cards.get(card.clone)
        if target is None:
            target = self._canonical_cards.get(self._normalize_code(card.clone))
        if target is None:
            return ()
        return self._resolve_abilities(target, seen)

    @classmethod
    def _normalize_code(cls, card_code: str) -> str:
        code = card_code.strip().upper()
        prefix, separator, suffix = code.rpartition("-")
        if not separator:
            return code
        match = cls._ENGLISH_MARKER_RE.match(suffix)
        if match:
            suffix = f"{match.group(1)}{match.group(2)}"
        return f"{prefix}-{suffix}"

    @classmethod
    def _is_english_code(cls, card_code: str) -> bool:
        _, separator, suffix = card_code.rpartition("-")
        return bool(separator and cls._ENGLISH_MARKER_RE.match(suffix))
