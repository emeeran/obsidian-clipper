# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.5] - 2026-12-14

### Added
- `.deb` desktop integration: an *Obsidian Clipper* app-menu launcher with
  Screenshot + OCR, Capture Clipboard and Install Keyboard Shortcuts actions,
  plus hicolor icons (16/48/128 px).

### Changed
- `wl-clipboard` moved from Suggests to Recommends, since text capture on Wayland
  needs it.
- `scripts/build-deb.sh` starts from a clean slate: it removes `build/`,
  `*.egg-info` and older `.deb`s in `dist/`.

## [1.0.4] - 2026-12-14

_Not released separately; shipped in 1.0.5._

### Added
- `{title}` and `{date}` placeholders in the target path, e.g.
  `OBSIDIAN_DEFAULT_NOTE=00-Inbox/00-Transit/clipped/{title}.md` gives one note
  per source, named after its page, PDF or window title.

## [1.0.3] - 2026-12-14

_Not released separately; shipped in 1.0.5._

### Changed
- A target ending in `.md`, including the default
  `OBSIDIAN_DEFAULT_NOTE=00-Inbox/Quick Captures.md`, is now appended to.
  Previously it quietly created a separate note per capture in that note's
  folder, so the configured note never received anything. Use the new
  `--new-note` flag, or a folder target such as `00-Inbox/`, for one note per
  capture.
- Success notifications name the note the capture went to.

## [1.0.2] - 2026-12-14

_Not released separately; shipped in 1.0.5._

### Changed — lighter footprint
- **No required Python dependencies.** The REST client now uses the stdlib
  (`http.client` + `ssl`) instead of `requests`; `.env` files are parsed
  in-house instead of `python-dotenv`; `tomllib` replaces `tomli`.
- **Pillow is optional** (`pip install 'obsidian-clipper[image]'`), needed only
  for `--image-format webp|jpeg` and OCR pre-processing. PNG screenshots are no
  longer decoded and re-encoded for nothing.
- **`--setup` replaces the textual TUI** (`--config-ui` kept as an alias): plain
  prompts that test the connection, offer to trust the plugin's self-signed TLS
  certificate, and *merge* into the existing `.env` instead of overwriting it.
- Python ≥ 3.11 is required (stdlib `tomllib`).
- The `.deb` is now ~35 KB and truly `Architecture: all` (it previously bundled
  Pillow's CPython-version-specific binaries); bytecode is compiled on install.
- Library API trimmed to the CLI's needs: removed `search`, `search_simple`,
  `get_tags`, `list_directory`, `get_active_file`, `get_periodic_note`,
  `copy_to_clipboard`, `get_logger`, `notify_warning`, `utils.retry`, and the
  per-exception attribute fields (context is kept in `.context`).
- Logging: console defaults to WARNING, `-v` INFO, `--debug` DEBUG; `--quiet`
  removed. A `LOG_FILE` always records at least INFO. The vestigial
  always-on `-o/--ocr` flag was removed (`--no-ocr` remains).

### Added
- `--install-shortcuts` / `--uninstall-shortcuts`: registers Ctrl+Alt+C (text)
  and Ctrl+Alt+S (screenshot) on GNOME, skipping keys already in use; prints
  ready-to-paste steps for KDE Plasma, Sway and Hyprland.
- **GNOME and KDE Plasma on Wayland.** Screenshots use `gnome-screenshot` /
  `spectacle` (new `--screenshot-tool` choices), falling back to flameshot;
  `grim` is no longer tried where it can't work. Window titles come from
  `kdotool` on KDE and, on GNOME, the *Focused Window D-Bus* or *Window Calls*
  Shell extension via `gdbus`.
- **Browser extension** (Chrome/Chromium/Brave, Manifest V3): toolbar button,
  Alt+Shift+O and context menu clip the selection with the page's real URL via
  a native messaging host; `--install-extension` registers it, and the `.deb`
  registers it system-wide. Notes get `source:` frontmatter, a linked title and
  "Retrieved …, from URL" citations.
- **Offline queue:** when Obsidian isn't running, captures (with screenshots) are
  stored in `$XDG_STATE_HOME/obsidian-clipper/queue/` and delivered after the
  next successful capture. Replaces the `obsidian://` URI fallback, which
  dropped screenshots and hit URI length limits (`OBSIDIAN_VAULT_NAME` removed).
- `OBSIDIAN_VERIFY_SSL` accepts a path to a certificate to trust.
- `$XDG_CONFIG_HOME` / `$XDG_STATE_HOME` are honoured.
- CI workflow: ruff, ruff format, mypy and tests on Python 3.11–3.13.
- `--selection {primary,clipboard}` to capture from the clipboard instead of
  the primary selection.
- Concurrent text + citation capture to reduce latency.
- Actionable message when no display server (X11/Wayland) is detected.

### Performance
- No preflight connection check before each capture; a refused connection fails
  immediately instead of spending ~2 s in retry back-off.
- Tesseract PSM 3 and 6 run in parallel.
- Window-title and selection tools are chosen for the running session
  (X11 / Wayland / Hyprland / Sway) instead of probing every tool.

### Fixed
- The documented GNOME `gsettings` shortcut recipe never appended its entries to
  `custom-keybindings`, so the shortcuts silently did nothing (and could
  overwrite an existing `custom2`/`custom3`).
- `--screenshot-tool scrot` always failed ("Unknown screenshot tool").
- Pressing Esc in the screenshot selector launched up to three more selection
  UIs; cancellation now stops the capture.
- `--annotate` auto-accepted the selection, skipping the annotation editor.
- `--pick` listed no notes (it read the server status endpoint, not the vault).
- Temporary screenshots leaked after `--dry-run` and the offline fallback;
  temp files now use an unpredictable name in a private directory.
- `--vault` was rejected when only vault-specific keys were set, and OCR
  ignored the vault's language settings.
- `--dry-run` no longer requires an API key.
- `--verbose` had no effect.
- Templates re-substituted placeholders that appeared inside captured text.
- Note filenames could contain `# ^ [ ] |` (breaking wikilinks); capturing the
  same text twice overwrote the first note.
- `load_dotenv()` searched upward from the package directory rather than the
  working directory, and the user config `.env` could not override `./.env`.
- webp screenshots now upload with the correct `image/webp` content type.
- EPUB reader "Atril" is no longer misspelled in citation title stripping.
- `--json-logs` / `LOG_FORMAT=json` now produces structured JSON logs.
- Periodic-note `period` is validated against supported values.

## [1.0.1] - 2024-01-15

### Added
- Initial release
- Text capture from X11 selection
- Screenshot capture with Flameshot/Grim support
- OCR processing with Tesseract
- Citation detection from PDF readers and browsers
- Obsidian Local REST API integration
- Configuration via environment variables
- Desktop notifications

### Security
- Path traversal protection
- API key handling via environment variables
- Input validation

[Unreleased]: https://github.com/emeeran/obsidian-clipper/compare/v1.0.5...HEAD
[1.0.5]: https://github.com/emeeran/obsidian-clipper/compare/v1.0.1...v1.0.5
[1.0.4]: https://github.com/emeeran/obsidian-clipper/compare/v1.0.1...v1.0.5
[1.0.3]: https://github.com/emeeran/obsidian-clipper/compare/v1.0.1...v1.0.5
[1.0.2]: https://github.com/emeeran/obsidian-clipper/compare/v1.0.1...v1.0.5
[1.0.1]: https://github.com/emeeran/obsidian-clipper/releases/tag/v1.0.1
