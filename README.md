# py-schwarz-proxy

Set a fine-grained GitHub token with read access to the private Weiss Simulator
card-data repository. Weiss Simulator translations are preferred; Encore Decks
text and machine translation are used when a card is missing or the GitHub data
cannot be loaded.

Predefined Simulator abilities (such as `*HandEncore` and
`*EarlyPlay4OrMore(Defense Force|Kaiju)`) are expanded from
`Weiss Schwarz_Data/StreamingAssets/CommonEffects_USER_REFERENCE.txt` in the
latest game release ZIP. The first card that needs these definitions downloads
the game ZIP (about 200 MB) and caches only the reference file. Subsequent runs
check the release and reuse the file when its asset ID is unchanged. Definitions
also work offline once cached; a failed refresh preserves valid cached data.

Parameters, trait alternatives, and multiple text lines are preserved in the
card's original ability order. Unknown references or definitions without readable
text still use Encore Decks, with a warning, so partial Sim text is never rendered.
References inside scripted effects are covered by the enclosing ability's text.

The cached `metadata.zip` is refreshed only when `metadata.manifest.json`
reports a different size or SHA-256 hash. Each run fetches the small manifest
once, then reuses the local archive when it matches. Under `cache/weiss_sim/`:

- `metadata.zip` stores the complete Sim dataset.
- `metadata.manifest.json` stores the upstream manifest, including any upstream
  update dates.
- `cache_info.json` stores the package hash, size, local `updated_at` date, and
  last successful `checked_at` date (UTC).
- `CommonEffects_USER_REFERENCE.txt` stores common effect definitions extracted
  from the game release; `common_effects_release.json` records its release,
  asset ID, and file hash.

If an update check or download fails, the last valid cached dataset is used.
Without a token, an existing archive can still be used offline, but updates
cannot be checked. The CLI reports when Sim data is unavailable or a card is
missing, so Encore fallback is visible. A missing token with no cached archive
causes fallback to Encore.

Cached card translations are checked against Sim on each run. Rendered images
are reused when their translation text is unchanged and regenerated when it
changes, including images previously rendered with Encore text.

```console
export WEISS_SIM_GITHUB_TOKEN=github_pat_...
```

Alternatively, add `WEISS_SIM_GITHUB_TOKEN=github_pat_...` to `.env.local` in
the project root. The CLI loads this ignored file automatically; an existing
shell environment value takes precedence.

Render the cards with the default text size:

```console
uv run python src/main.py DECK_ID
```

Choose a preferred text size with `--text-size`. For example:

```console
uv run python src/main.py --text-size 0.4 DECK_ID
uv run python src/main.py --text-size 0.7 DECK_ID
```

The default is `0.52`. A larger number makes text larger; a smaller number makes
it smaller. If a card's text cannot fit at your preferred size, the renderer
automatically reduces it just enough to fit.
