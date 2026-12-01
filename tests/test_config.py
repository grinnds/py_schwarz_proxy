import argparse
import os
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import main as cli  # noqa: E402


class LocalEnvironmentTests(unittest.TestCase):
    def _run_cli(self, project_root: Path) -> str | None:
        observed_tokens: list[str | None] = []
        args = argparse.Namespace(deck_id="test-deck", text_size=0.52)
        with (
            patch("main.__file__", str(project_root / "src" / "main.py")),
            patch("main.parse_args", return_value=args),
            patch("main.logging.basicConfig"),
            patch("main.EncoreClient") as client,
            patch("main.EnglishCardRenderer") as renderer,
        ):
            client.return_value.get_deck.return_value.cards = []
            renderer.side_effect = lambda **kwargs: observed_tokens.append(
                os.environ.get("WEISS_SIM_GITHUB_TOKEN")
            )
            self.assertEqual(cli.main(), 0)
            client.return_value.get_deck.assert_called_once_with("test-deck")
        return observed_tokens[0]

    def test_local_token_is_loaded_before_renderer_from_project_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "project"
            root.mkdir()
            (root / ".env.local").write_text(
                'WEISS_SIM_GITHUB_TOKEN="local-test-token"\n', encoding="utf-8"
            )
            with patch.dict(os.environ, {}, clear=True), chdir(temp_dir):
                self.assertEqual(self._run_cli(root), "local-test-token")

    def test_shell_token_takes_precedence_over_local_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".env.local").write_text(
                "WEISS_SIM_GITHUB_TOKEN=local-test-token\n", encoding="utf-8"
            )
            with patch.dict(
                os.environ, {"WEISS_SIM_GITHUB_TOKEN": "shell-test-token"}, clear=True
            ):
                self.assertEqual(self._run_cli(root), "shell-test-token")

    def test_missing_local_file_is_optional(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(os.environ, {}, clear=True):
                self.assertIsNone(self._run_cli(Path(temp_dir)))


if __name__ == "__main__":
    unittest.main()
