import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from encore_normalizer import EncoreDecksNormalizer  # noqa: E402
from models import Card, CardLocale  # noqa: E402
from rendering import EnglishCardRenderer  # noqa: E402
from weiss_sim_client import WeissSimClient, WeissSimError  # noqa: E402


class FakeResponse:
    def __init__(self, content: bytes, status_code: int = 200) -> None:
        self.content = content
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code != 200:
            raise FakeHTTPError(self)


class FakeHTTPError(RuntimeError):
    def __init__(self, response: FakeResponse) -> None:
        self.response = response


class FakeReposClient:
    def __init__(self, package: bytes, manifest: bytes | None = None) -> None:
        self.responses = {
            "metadata.manifest.json": FakeResponse(
                manifest or make_manifest(package)
            ),
            "metadata.zip": FakeResponse(package),
        }
        self.requests: list[tuple[str, str, str]] = []
        self.release_requests: list[str] = []
        self.release = FakeResponse(b'{"tag_name": "test", "assets": []}')
        self.release_asset = FakeResponse(b"")

    def get_content(
        self,
        owner: str,
        repo: str,
        path: str,
    ) -> FakeResponse:
        self.requests.append((owner, repo, path))
        return self.responses[path]

    def get_latest_release(
        self, owner: str, repo: str, *, headers: dict[str, str]
    ) -> FakeResponse:
        self.release_requests.append("latest")
        return self.release

    def get_release_asset(
        self, owner: str, repo: str, asset_id: int, *, headers: dict[str, str]
    ) -> FakeResponse:
        self.release_requests.append(f"asset:{asset_id}")
        if headers.get("Accept") != "application/octet-stream":
            raise AssertionError("Release asset must be requested as binary")
        return self.release_asset


class FakeRestClient:
    def __init__(self, package: bytes, manifest: bytes | None = None) -> None:
        self.repos = FakeReposClient(package, manifest)


class FakeGitHub:
    def __init__(self, package: bytes, manifest: bytes | None = None) -> None:
        self.rest = FakeRestClient(package, manifest)


class FakeTranslator:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def translate(self, text: str, **kwargs: object) -> str:
        self.texts.append(text)
        return f"Translated: {text}"


class FakeWeissSimClient:
    def __init__(
        self,
        abilities: list[str] | None = None,
        error: WeissSimError | None = None,
    ) -> None:
        self.abilities = abilities
        self.error = error
        self.card_codes: list[str] = []

    def get_abilities(self, card_code: str) -> list[str] | None:
        self.card_codes.append(card_code)
        if self.error:
            raise self.error
        return self.abilities


def make_metadata_zip(card_data: str) -> bytes:
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("Cards/Test/S01/CardData.txt", card_data)
    return package.getvalue()


def make_manifest(package: bytes) -> bytes:
    return json.dumps(
        {
            "manifestVersion": 1,
            "packageType": "full_data",
            "rootDirectory": "Cards",
            "package": {
                "filename": "metadata.zip",
                "size": len(package),
                "sha256": hashlib.sha256(package).hexdigest(),
            },
        }
    ).encode()


def add_common_effects_release(
    github: FakeGitHub,
    text: str,
    *,
    asset_id: int = 123,
    entry: str = (
        "Game/Weiss Schwarz_Data/StreamingAssets/CommonEffects_USER_REFERENCE.txt"
    ),
) -> bytes:
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr(entry, text.encode("utf-16"))
    data = package.getvalue()
    github.rest.repos.release = FakeResponse(json.dumps({
        "tag_name": f"test-{asset_id}",
        "assets": [{
            "id": asset_id, "name": "Weiss-Sim-test.zip", "size": len(data),
        }],
    }).encode())
    github.rest.repos.release_asset = FakeResponse(data)
    return data


def make_mixed_encoding_metadata_zip() -> bytes:
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr(
            "Cards/Utf8/S01/CardData.txt",
            "Character: UTF/S01-E001\nText Auto: UTF-8 text.\nEndCard\n",
        )
        archive.writestr(
            "Cards/Utf16/S02/CardData.txt",
            (
                "Character: UTF/S02-E001\n"
                "Text Auto: UTF-16 text.\n"
                "EndCard\n"
            ).encode("utf-16"),
        )
    return package.getvalue()


def make_card() -> Card:
    return Card.model_construct(
        database_id="card-id",
        card_code="TST/S01-001",
        image_path="JP/TST/S01/001.png",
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


class WeissSimClientTests(unittest.TestCase):
    def test_package_is_parsed_by_canonical_card_code_and_cached(self) -> None:
        package = make_metadata_zip(
            """Character: TST/S01-E001
Text Auto: [<sprite name="1cost"/>] Draw a card.
EndCard

Character: TST/S01-E002
Clone TST/S01-E001
EndCard"""
            + "\t\n"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            github = FakeGitHub(package)
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=github,
            )

            first = client.get_abilities("TST/S01-001")
            cloned = client.get_abilities("TST/S01-002")
            second = client.get_abilities("TST/S01-001")

            self.assertEqual(first, ["Auto: [(1)] Draw a card."])
            self.assertEqual(cloned, first)
            self.assertEqual(second, first)
            self.assertEqual(
                github.rest.repos.requests,
                [
                    (
                        "CCondeluci",
                        "weiss-sim-card-data",
                        "metadata.manifest.json",
                    ),
                    ("CCondeluci", "weiss-sim-card-data", "metadata.zip"),
                ],
            )
            self.assertEqual(
                (Path(temp_dir) / "weiss_sim" / "metadata.zip").read_bytes(),
                package,
            )

    def test_missing_card_or_readable_text_returns_none(self) -> None:
        package = make_metadata_zip(
            """Character: TST/S01-E001
Name Card without rules text
EndCard
"""
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=FakeGitHub(package),
            )

            self.assertIsNone(client.get_abilities("TST/S01-001"))
            self.assertIsNone(client.get_abilities("TST/S01-999"))

    def test_predefined_references_do_not_return_partial_text(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\n"
            "*EarlyPlay4OrMore(Defense Force|Kaiju)\n"
            "Text Auto: Draw a card.\n"
            "*HandEncoreTrait(Defense Force|Kaiju)\n"
            "EndCard\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir, token="test-token", github=FakeGitHub(package)
            )
            with self.assertLogs("weiss_sim_client", level="WARNING") as logs:
                self.assertIsNone(client.get_abilities("TST/S01-001"))

            warning = " ".join(logs.output)
            self.assertIn("TST/S01-E001", warning)
            self.assertIn("*EarlyPlay4OrMore(Defense Force|Kaiju)", warning)
            self.assertIn("*HandEncoreTrait(Defense Force|Kaiju)", warning)

    def test_clone_of_reference_only_card_returns_none(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\n"
            "*FreeRunner\n"
            "EndCard\n"
            "Character: TST/S01-E002\n"
            "Clone TST/S01-E001\n"
            "EndCard\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir, token="test-token", github=FakeGitHub(package)
            )
            with self.assertLogs("weiss_sim_client", level="WARNING"):
                self.assertIsNone(client.get_abilities("TST/S01-002"))

    def test_nested_references_and_text_are_not_separate_abilities(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\n"
            "  Auto: OnPlay\n"
            "  {\n"
            "    GainEffect\n"
            "    {\n"
            "      *HandEncore\n"
            "      Text Auto: Nested text.\n"
            "    }\n"
            "    *OptionalHeal\n"
            "  }\n"
            "  Text Auto: Heal and gain hand encore.\n"
            "EndCard\n"
            "Character: TST/S01-E002\n"
            "Text Auto: Another card.\n"
            "EndCard\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir, token="test-token", github=FakeGitHub(package)
            )
            self.assertEqual(
                client.get_abilities("TST/S01-001"),
                ["Auto: Heal and gain hand encore."],
            )
            self.assertEqual(
                client.get_abilities("TST/S01-002"), ["Auto: Another card."]
            )

    def test_matching_cached_package_only_downloads_manifest(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Cached.\nEndCard\n"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "weiss_sim" / "metadata.zip"
            cache_path.parent.mkdir(parents=True)
            cache_path.write_bytes(package)
            github = FakeGitHub(package)
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=github,
            )

            self.assertEqual(
                client.get_abilities("TST/S01-001"),
                ["Auto: Cached."],
            )
            self.assertEqual(
                github.rest.repos.requests,
                [
                    (
                        "CCondeluci",
                        "weiss-sim-card-data",
                        "metadata.manifest.json",
                    )
                ],
            )

    def test_stale_cached_package_is_replaced(self) -> None:
        old_package = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Old.\nEndCard\n"
        )
        new_package = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: New.\nEndCard\n"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "weiss_sim" / "metadata.zip"
            cache_path.parent.mkdir(parents=True)
            cache_path.write_bytes(old_package)
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=FakeGitHub(new_package),
            )

            self.assertEqual(
                client.get_abilities("TST/S01-001"),
                ["Auto: New."],
            )
            self.assertEqual(cache_path.read_bytes(), new_package)

    def test_manifest_and_update_dates_are_saved_across_runs(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Cached.\nEndCard\n"
        )
        first_date = datetime(2026, 11, 20, tzinfo=timezone.utc)
        second_date = datetime(2026, 11, 21, tzinfo=timezone.utc)
        manifest = json.loads(make_manifest(package))
        manifest["generatedAtUtc"] = "2026-11-19T12:00:00Z"
        manifest_bytes = json.dumps(manifest).encode()

        with tempfile.TemporaryDirectory() as temp_dir:
            info_path = Path(temp_dir) / "weiss_sim" / "cache_info.json"
            with patch("weiss_sim_client.datetime", wraps=datetime) as clock:
                clock.now.side_effect = [first_date, second_date]
                first = WeissSimClient(
                    cache_dir=temp_dir,
                    token="test-token",
                    github=FakeGitHub(package, manifest_bytes),
                )
                first.get_abilities("TST/S01-001")
                info = json.loads(info_path.read_bytes())
                self.assertEqual(info["updated_at"], first_date.isoformat())
                self.assertEqual(info["checked_at"], first_date.isoformat())
                archive_path = info_path.with_name("metadata.zip")
                archive_modified = archive_path.stat().st_mtime_ns

                github = FakeGitHub(package, manifest_bytes)
                second = WeissSimClient(
                    cache_dir=temp_dir, token="test-token", github=github
                )
                second.get_abilities("TST/S01-001")

            info = json.loads(info_path.read_bytes())
            self.assertEqual(info["updated_at"], first_date.isoformat())
            self.assertEqual(info["checked_at"], second_date.isoformat())
            self.assertEqual(info["sha256"], hashlib.sha256(package).hexdigest())
            self.assertEqual(archive_path.stat().st_mtime_ns, archive_modified)
            self.assertEqual(len(github.rest.repos.requests), 1)
            self.assertEqual(
                info_path.with_name("metadata.manifest.json").read_bytes(),
                manifest_bytes,
            )

    def test_package_update_advances_saved_update_date(self) -> None:
        old = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Old.\nEndCard\n"
        )
        new = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: New.\nEndCard\n"
        )
        dates = [
            datetime(2026, 11, 20, tzinfo=timezone.utc),
            datetime(2026, 11, 21, tzinfo=timezone.utc),
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("weiss_sim_client.datetime", wraps=datetime) as clock:
                clock.now.side_effect = dates
                for package in (old, new):
                    client = WeissSimClient(
                        cache_dir=temp_dir,
                        token="test-token",
                        github=FakeGitHub(package),
                    )
                    client.get_abilities("TST/S01-001")
            info_path = Path(temp_dir) / "weiss_sim" / "cache_info.json"
            info = json.loads(info_path.read_bytes())
            self.assertEqual(info["updated_at"], dates[1].isoformat())
            self.assertEqual(info["sha256"], hashlib.sha256(new).hexdigest())

    def test_cached_package_is_available_without_token(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Offline.\nEndCard\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "weiss_sim" / "metadata.zip"
            cache_path.parent.mkdir(parents=True)
            cache_path.write_bytes(package)
            github = FakeGitHub(package)
            client = WeissSimClient(cache_dir=temp_dir, github=github)

            with self.assertLogs("weiss_sim_client", level="WARNING"):
                self.assertEqual(
                    client.get_abilities("TST/S01-001"), ["Auto: Offline."]
                )
            self.assertEqual(github.rest.repos.requests, [])

    def test_missing_token_without_cache_explains_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            github = FakeGitHub(b"unused")
            client = WeissSimClient(cache_dir=temp_dir, github=github)
            with self.assertRaisesRegex(WeissSimError, "WEISS_SIM_GITHUB_TOKEN"):
                client.get_abilities("TST/S01-001")
            self.assertEqual(github.rest.repos.requests, [])

    def test_authentication_failure_reports_status_and_is_not_retried(self) -> None:
        github = FakeGitHub(b"unused")
        github.rest.repos.responses["metadata.manifest.json"] = FakeResponse(
            b"not found", status_code=404
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir, token="test-token", github=github
            )
            for code in ("TST/S01-001", "TST/S01-002"):
                with self.assertRaisesRegex(WeissSimError, "HTTP 404.*read access"):
                    client.get_abilities(code)
            self.assertEqual(len(github.rest.repos.requests), 1)

    def test_failed_update_preserves_last_valid_package_and_dates(self) -> None:
        old = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Old.\nEndCard\n"
        )
        new = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: New.\nEndCard\n"
        )
        for failure in ("manifest", "download", "checksum", "zip", "cards"):
            with self.subTest(failure=failure):
                with tempfile.TemporaryDirectory() as temp_dir:
                    WeissSimClient(
                        cache_dir=temp_dir,
                        token="test-token",
                        github=FakeGitHub(old),
                    ).get_abilities("TST/S01-001")
                    cache_dir = Path(temp_dir) / "weiss_sim"
                    previous_files = {
                        path.name: path.read_bytes() for path in cache_dir.iterdir()
                    }
                    github = FakeGitHub(new)
                    if failure == "manifest":
                        github.rest.repos.responses["metadata.manifest.json"] = (
                            FakeResponse(b"unavailable", status_code=503)
                        )
                    elif failure == "download":
                        github.rest.repos.responses["metadata.zip"] = FakeResponse(
                            b"unavailable", status_code=503
                        )
                    elif failure == "checksum":
                        github.rest.repos.responses["metadata.zip"] = FakeResponse(
                            b"wrong package"
                        )
                    elif failure == "zip":
                        github = FakeGitHub(b"not a zip")
                    else:
                        github = FakeGitHub(make_metadata_zip("not card data"))
                    client = WeissSimClient(
                        cache_dir=temp_dir, token="test-token", github=github
                    )
                    with self.assertLogs("weiss_sim_client", level="WARNING"):
                        self.assertEqual(
                            client.get_abilities("TST/S01-001"), ["Auto: Old."]
                        )
                    self.assertEqual(
                        {
                            path.name: path.read_bytes()
                            for path in cache_dir.iterdir()
                        },
                        previous_files,
                    )

    def test_corrupt_cached_archive_is_replaced(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\nText Auto: Valid.\nEndCard\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "weiss_sim" / "metadata.zip"
            cache_path.parent.mkdir(parents=True)
            cache_path.write_bytes(b"broken archive")
            client = WeissSimClient(
                cache_dir=temp_dir, token="test-token", github=FakeGitHub(package)
            )
            self.assertEqual(
                client.get_abilities("TST/S01-001"), ["Auto: Valid."]
            )
            self.assertEqual(cache_path.read_bytes(), package)

    def test_package_supports_utf8_and_utf16_card_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=FakeGitHub(make_mixed_encoding_metadata_zip()),
            )

            self.assertEqual(
                client.get_abilities("UTF/S01-001"),
                ["Auto: UTF-8 text."],
            )
            self.assertEqual(
                client.get_abilities("UTF/S02-001"),
                ["Auto: UTF-16 text."],
            )

    def test_invalid_package_raises_client_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=FakeGitHub(b"not a zip"),
            )

            with self.assertRaisesRegex(WeissSimError, "Invalid"):
                client.get_abilities("TST/S01-001")

    def test_text_colon_and_simulator_markup_are_normalized(self) -> None:
        package = make_metadata_zip(
            "Event: TST/S01-E001\n"
            "Text: <b><color=red>REPLAY</color></b> Choose a climax with a "
            '<sprite name="mini_choice"/> icon.\\\\nThis lasts '
            '<sprite name="1turn"/>.\n'
            "EndCard\n"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            client = WeissSimClient(
                cache_dir=temp_dir,
                token="test-token",
                github=FakeGitHub(package),
            )

            self.assertEqual(
                client.get_abilities("TST/S01-001"),
                [
                    "REPLAY Choose a climax with a CHOICE icon. "
                    "This lasts 1 TURN."
                ],
            )


class CommonEffectsReleaseTests(unittest.TestCase):
    CARD_DATA = (
        "Character: TST/S01-E001\n"
        "Text Auto: First ability.\n"
        "*GlobalPower(500,Defense Force|Kaiju)\n"
        "Text Auto: Last ability.\n"
        "*HandEncore\n"
        "EndCard\n"
        "Character: TST/S01-E002\nClone TST/S01-E001\nEndCard\n"
    )
    EFFECTS = (
        "Define: GlobalPower(POWER,TRAITLIST)\n"
        "Cont: GiveAll\n{\nGainPower POWER\n}\n"
        "Text Cont: All other $TRAITLIST characters get +POWER power.\n"
        "Define: HandEncore\n"
        'Text Auto: ENCORE [<sprite name="1cost"/> Discard a character]\n'
    )
    EXPECTED = [
        "Auto: First ability.",
        "Cont: All other <Defense Force> or <Kaiju> characters get +500 power.",
        "Auto: Last ability.",
        "Auto: ENCORE [(1) Discard a character]",
    ]

    def test_release_definitions_expand_in_order_and_clones_inherit_them(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            github = FakeGitHub(make_metadata_zip(self.CARD_DATA))
            add_common_effects_release(github, self.EFFECTS)
            client = WeissSimClient(temp_dir, token="test-token", github=github)
            self.assertEqual(client.get_abilities("TST/S01-001"), self.EXPECTED)
            self.assertEqual(client.get_abilities("TST/S01-002"), self.EXPECTED)
            self.assertEqual(
                github.rest.repos.release_requests, ["latest", "asset:123"]
            )
            info_path = Path(temp_dir) / "weiss_sim/common_effects_release.json"
            self.assertEqual(json.loads(info_path.read_bytes())["asset_id"], 123)

            github.rest.repos.release_requests.clear()
            second = WeissSimClient(temp_dir, token="test-token", github=github)
            self.assertEqual(second.get_abilities("TST/S01-001"), self.EXPECTED)
            self.assertEqual(github.rest.repos.release_requests, ["latest"])

    def test_cached_definitions_work_without_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            cache = Path(temp_dir) / "weiss_sim"
            cache.mkdir()
            (cache / "metadata.zip").write_bytes(make_metadata_zip(self.CARD_DATA))
            (cache / "CommonEffects_USER_REFERENCE.txt").write_text(self.EFFECTS)
            github = FakeGitHub(b"unused")
            client = WeissSimClient(temp_dir, github=github)
            with self.assertLogs("weiss_sim_client", level="WARNING"):
                self.assertEqual(client.get_abilities("TST/S01-001"), self.EXPECTED)
            self.assertEqual(github.rest.repos.release_requests, [])
            self.assertEqual(github.rest.repos.requests, [])

    def test_new_release_refreshes_definitions(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            github = FakeGitHub(make_metadata_zip(self.CARD_DATA))
            add_common_effects_release(github, self.EFFECTS)
            client = WeissSimClient(temp_dir, token="test-token", github=github)
            client.get_abilities("TST/S01-001")
            add_common_effects_release(
                github, self.EFFECTS.replace("Discard a character", "Updated"),
                asset_id=456,
            )
            github.rest.repos.release_requests.clear()
            client = WeissSimClient(temp_dir, token="test-token", github=github)
            self.assertEqual(
                client.get_abilities("TST/S01-001")[-1], "Auto: ENCORE [(1) Updated]"
            )
            self.assertEqual(
                github.rest.repos.release_requests, ["latest", "asset:456"]
            )

    def test_modified_or_invalid_cache_is_repaired_from_same_release(self) -> None:
        for contents in ("invalid reference", self.EFFECTS.replace("All", "Changed")):
            with (
                self.subTest(contents=contents),
                tempfile.TemporaryDirectory() as temp_dir,
            ):
                github = FakeGitHub(make_metadata_zip(self.CARD_DATA))
                add_common_effects_release(github, self.EFFECTS)
                client = WeissSimClient(temp_dir, token="test-token", github=github)
                client.get_abilities("TST/S01-001")
                path = Path(temp_dir) / "weiss_sim/CommonEffects_USER_REFERENCE.txt"
                path.write_text(contents)
                github.rest.repos.release_requests.clear()
                client = WeissSimClient(temp_dir, token="test-token", github=github)
                with patch("weiss_sim_client.logger"):
                    self.assertEqual(client.get_abilities("TST/S01-001"), self.EXPECTED)
                self.assertEqual(
                    github.rest.repos.release_requests, ["latest", "asset:123"]
                )

    def test_failed_refresh_preserves_valid_cached_definitions(self) -> None:
        for failure in ("release", "download", "zip", "missing", "invalid", "size"):
            with (
                self.subTest(failure=failure),
                tempfile.TemporaryDirectory() as temp_dir,
            ):
                github = FakeGitHub(make_metadata_zip(self.CARD_DATA))
                add_common_effects_release(github, self.EFFECTS)
                client = WeissSimClient(temp_dir, token="test-token", github=github)
                client.get_abilities("TST/S01-001")
                cache = Path(temp_dir) / "weiss_sim"
                names = (
                    "CommonEffects_USER_REFERENCE.txt", "common_effects_release.json"
                )
                before = {name: (cache / name).read_bytes() for name in names}
                add_common_effects_release(github, self.EFFECTS, asset_id=456)
                if failure == "release":
                    github.rest.repos.release = FakeResponse(b"offline", 503)
                elif failure == "download":
                    github.rest.repos.release_asset = FakeResponse(b"offline", 503)
                elif failure == "zip":
                    size = len(github.rest.repos.release_asset.content)
                    github.rest.repos.release_asset = FakeResponse(b"x" * size)
                elif failure == "missing":
                    add_common_effects_release(
                        github, self.EFFECTS, asset_id=456, entry="other.txt"
                    )
                elif failure == "invalid":
                    add_common_effects_release(github, "not definitions", asset_id=456)
                else:
                    github.rest.repos.release_asset = FakeResponse(b"truncated")
                client = WeissSimClient(temp_dir, token="test-token", github=github)
                with self.assertLogs("weiss_sim_client", level="WARNING"):
                    self.assertEqual(client.get_abilities("TST/S01-001"), self.EXPECTED)
                self.assertEqual(
                    {name: (cache / name).read_bytes() for name in names}, before
                )

    def test_resolved_definitions_replace_encore_translation_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            github = FakeGitHub(make_metadata_zip(self.CARD_DATA))
            add_common_effects_release(github, self.EFFECTS)
            cache = Path(temp_dir) / "translations/card-id.json"
            cache.parent.mkdir()
            cache.write_text(json.dumps({
                "source": "encoredecks", "abilities": ["Old"],
            }))
            translator = FakeTranslator()
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir, translator=translator,
                weiss_sim_client=WeissSimClient(
                    temp_dir, token="test-token", github=github
                ),
            )
            self.assertEqual(
                renderer.get_english_text(make_card()).abilities, self.EXPECTED
            )
            self.assertEqual(json.loads(cache.read_bytes())["source"], "weiss_sim")
            self.assertEqual(translator.texts, [])


class TranslationFallbackTests(unittest.TestCase):
    def test_unresolved_references_replace_cached_partial_sim_text(self) -> None:
        package = make_metadata_zip(
            "Character: TST/S01-E001\n"
            "Text Auto: Draw a card.\n"
            "*HandEncore\n"
            "EndCard\n"
        )
        card = make_card()
        card.locale["EN"].ability = [
            "Auto: Draw a card.",
            "Auto: ENCORE [Put 1 character from your hand into your waiting room]",
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "translations" / "card-id.json"
            cache_path.parent.mkdir(parents=True)
            cache_path.write_text(
                json.dumps({"source": "weiss_sim", "abilities": ["Auto: Draw a card."]})
            )
            translator = FakeTranslator()
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=translator,
                weiss_sim_client=WeissSimClient(
                    cache_dir=temp_dir,
                    token="test-token",
                    github=FakeGitHub(package),
                ),
            )
            with self.assertLogs("weiss_sim_client", level="WARNING"):
                text = renderer.get_english_text(card)

            self.assertEqual(text.abilities, card.locale["EN"].ability)
            self.assertEqual(renderer.get_english_text(card), text)
            self.assertEqual(translator.texts, [])
            cached = json.loads(cache_path.read_bytes())
            self.assertEqual(cached["source"], "encoredecks")
            self.assertEqual(cached["abilities"], text.abilities)

    def test_existing_encore_and_sim_translations_are_refreshed_from_sim(self) -> None:
        for source in ("encoredecks", "weiss_sim"):
            with self.subTest(source=source):
                with tempfile.TemporaryDirectory() as temp_dir:
                    cache_path = (
                        Path(temp_dir) / "translations" / "card-id.json"
                    )
                    cache_path.parent.mkdir(parents=True)
                    cache_path.write_text(
                        json.dumps({"source": source, "abilities": ["Old text"]})
                    )
                    translator = FakeTranslator()
                    sim = FakeWeissSimClient(["Auto: Updated Sim text."])
                    renderer = EnglishCardRenderer(
                        cache_dir=temp_dir,
                        translator=translator,
                        weiss_sim_client=sim,
                    )

                    text = renderer.get_english_text(make_card())

                    self.assertEqual(text.abilities, ["Auto: Updated Sim text."])
                    self.assertEqual(translator.texts, [])
                    self.assertEqual(
                        json.loads(cache_path.read_bytes())["source"], "weiss_sim"
                    )

    def test_unavailable_sim_preserves_cached_text_and_warns_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            card = make_card()
            other_card = card.model_copy(update={"database_id": "other-card"})
            cache_dir = Path(temp_dir) / "translations"
            cache_dir.mkdir(parents=True)
            for cached_card in (card, other_card):
                (cache_dir / f"{cached_card.database_id}.json").write_text(
                    json.dumps(
                        {"source": "weiss_sim", "abilities": ["Cached Sim text"]}
                    )
                )
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=FakeTranslator(),
                weiss_sim_client=FakeWeissSimClient(error=WeissSimError("offline")),
            )
            with self.assertLogs("rendering", level="WARNING") as logs:
                for cached_card in (card, other_card):
                    self.assertEqual(
                        renderer.get_english_text(cached_card).abilities,
                        ["Cached Sim text"],
                    )
            self.assertEqual(len(logs.output), 1)
            self.assertIn("offline", logs.output[0])

    def test_removed_sim_text_falls_back_to_encore(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "translations" / "card-id.json"
            cache_path.parent.mkdir(parents=True)
            cache_path.write_text(
                json.dumps({"source": "weiss_sim", "abilities": ["Removed"]})
            )
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=FakeTranslator(),
                weiss_sim_client=FakeWeissSimClient(),
            )
            self.assertTrue(
                renderer.get_english_text(make_card()).abilities[0].startswith(
                    "Translated:"
                )
            )
            self.assertEqual(
                json.loads(cache_path.read_bytes())["source"], "encoredecks"
            )

    def test_legacy_image_cache_does_not_skip_sim_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            card = make_card().model_copy(update={"card_type": "CH"})
            sim = FakeWeissSimClient(["AUTO - Sim text."])
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=FakeTranslator(),
                weiss_sim_client=sim,
            )
            path = renderer._image_cache_path(card.image_path)
            path.parent.mkdir(parents=True)
            path.write_bytes(b"old Encore image")
            with patch("rendering.render_english_text", return_value=b"Sim image"):
                self.assertEqual(renderer.render(card, b"source"), b"Sim image")
            self.assertEqual(sim.card_codes, [card.card_code])
            self.assertEqual(path.read_bytes(), b"Sim image")

    def test_rendered_image_is_reused_until_sim_text_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            card = make_card().model_copy(update={"card_type": "CH"})
            source = io.BytesIO()
            Image.new("RGB", (400, 557), (100, 120, 140)).save(source, format="PNG")

            def make_renderer(abilities: list[str]) -> EnglishCardRenderer:
                return EnglishCardRenderer(
                    cache_dir=temp_dir,
                    translator=FakeTranslator(),
                    weiss_sim_client=FakeWeissSimClient(abilities),
                )

            first = make_renderer(["AUTO - Original Sim text."]).render(
                card, source.getvalue()
            )
            with patch("rendering.render_english_text") as render:
                same = make_renderer(["AUTO - Original Sim text."]).render(
                    card, source.getvalue()
                )
                render.assert_not_called()
            updated = make_renderer(["AUTO - Updated Sim text. Draw a card."]).render(
                card, source.getvalue()
            )

            self.assertEqual(first, same)
            self.assertTrue(updated.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertNotEqual(first, updated)

    def test_weiss_sim_translation_is_preferred_and_cached(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            translator = FakeTranslator()
            weiss_client = FakeWeissSimClient(["Auto: Draw a card."])
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=translator,
                weiss_sim_client=weiss_client,
            )

            first = renderer.get_english_text(make_card())
            second = renderer.get_english_text(make_card())

            self.assertEqual(first.abilities, ["Auto: Draw a card."])
            self.assertEqual(second, first)
            self.assertEqual(weiss_client.card_codes, ["TST/S01-001"])
            self.assertEqual(translator.texts, [])
            cached = json.loads(
                (Path(temp_dir) / "translations" / "card-id.json").read_text()
            )
            self.assertEqual(cached["source"], "weiss_sim")

    def test_encore_normalizer_is_used_when_weiss_sim_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            translator = FakeTranslator()
            weiss_client = FakeWeissSimClient(
                error=WeissSimError("GitHub unavailable")
            )
            renderer = EnglishCardRenderer(
                cache_dir=temp_dir,
                translator=translator,
                weiss_sim_client=weiss_client,
            )

            with self.assertLogs("rendering", level="WARNING"):
                text = renderer.get_english_text(make_card())

            self.assertTrue(text.abilities[0].startswith("Translated:"))
            self.assertEqual(len(translator.texts), 1)
            cached = json.loads(
                (Path(temp_dir) / "translations" / "card-id.json").read_text()
            )
            self.assertEqual(cached["source"], "encoredecks")

    def test_encore_normalizer_joins_continuation_lines(self) -> None:
        translator = FakeTranslator()
        normalizer = EncoreDecksNormalizer(translator)

        normalized = normalizer.normalize_abilities(
            ["AUTO - First line", "1) continuation", "*Note: metadata"]
        )

        self.assertEqual(normalized, ["AUTO - First line 1) continuation"])


if __name__ == "__main__":
    unittest.main()
