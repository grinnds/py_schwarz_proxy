# Repository Guidelines

## Project Structure & Module Organization

Application code lives in `src/`. `main.py` is the command-line entry point,
`client.py` fetches and caches Encore Decks data, `models.py` defines Pydantic
API models, and `rendering.py` coordinates translation and image rendering.
Card-specific drawing logic belongs in `src/card_renderers/`; keep shared layout
helpers in `common.py`. Tests live in `tests/` and currently use a single
`test_cache.py` module. Runtime downloads and generated card images go under
`cache/`, which is intentionally ignored by Git. There is no committed assets
directory.

## Build, Test, and Development Commands

- `nix develop`: enter the Python 3.13 development shell with `uv` available.
- `uv sync`: create/update `.venv` from `pyproject.toml` and `uv.lock`.
- `uv run python -m unittest discover -s tests -v`: run the complete test suite.
- `uv run python src/main.py --text-size 0.52`: render the configured deck;
  adjust the value to compare text sizes.
- `uv run python src/main.py --help`: inspect supported CLI options without
  contacting the remote API.

This project has no separate build step. Keep `uv.lock` synchronized when
dependencies change.

## Coding Style & Naming Conventions

Use four-space indentation, type annotations, and standard PEP 8 naming:
`snake_case` for functions and modules, `PascalCase` for classes, and
`UPPER_CASE` for constants. Prefer small, single-purpose functions and explicit
validation at file/network boundaries. Keep lines at or below 88 characters.
No formatter or linter is configured yet, so preserve the existing import and
layout style and review changes manually.

## Testing Guidelines

Tests use Python's `unittest`; name files `test_*.py`, classes `*Tests`, and
methods `test_<expected_behavior>`. Use temporary directories, fake sessions,
and in-memory OpenCV images so tests remain deterministic and offline. Add a
regression test for every cache, validation, dispatch, or rendering behavior
change. No coverage threshold is currently enforced.

## Commit & Pull Request Guidelines

The repository has no commit history, so no established message convention
exists. Use short imperative subjects such as `Add configurable text sizing`,
and keep each commit focused. Pull requests should explain the behavior change,
list verification commands, and link related issues. Include before/after card
images when rendering output changes. Do not commit `.venv`, `cache/`, API
responses, generated images, credentials, or local proxy configuration.
