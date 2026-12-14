# Obsidian Clipper

A fast, secure Linux CLI for capturing highlighted text, screenshots, and OCR
content directly into your [Obsidian](https://obsidian.md) vault via the
[Local REST API](https://github.com/cpbotha/obsidian-local-rest-api) plugin —
with automatic citations from PDFs, EPUBs, browsers, and code editors.

Bind it to a hotkey, highlight something, press the key, and it's in your vault
with a citation before your finger leaves the keyboard.

```bash
obsidian-clipper        # capture highlighted text + auto citation
obsidian-clipper -s     # screenshot + OCR + citation
```

> 📖 **[Full user manual → docs/manual.md](docs/manual.md)** — every flag,
> template, profile, and the Python API.

---

## Features

- **Text capture** — primary selection (X11) or clipboard, with `--selection`
- **Screenshot capture** — flameshot / gnome-screenshot / spectacle / grim+slurp / scrot, with annotation
- **Auto-OCR** — Tesseract text extraction, multi-language (`eng+deu`)
- **Citation detection** — PDFs, EPUBs, browsers, JetBrains/VSCode, Zotero, LibreOffice
- **Capture profiles** — built-in `research` / `quick` / `code` / `web` + your own via TOML
- **Templates** — `{{placeholders}}`, `{{#if}}`/`{{#unless}}`/`{{#each}}`, `@file` & named templates
- **Multi-vault** — `--vault work` reads `OBSIDIAN_WORK_*` config
- **Daily notes** — `--daily` appends to today's note
- **Browser extension** — clip selections with the page's real URL from Chrome/Chromium/Brave
- **Offline queue** — captures made while Obsidian is closed are saved locally and delivered on the next run
- **Lightweight** — zero required Python dependencies (stdlib only); Pillow optional for webp/jpeg
- **Secure** — path-traversal protection on every API path, no shell injection, env-based keys
- **Desktop notifications** — feedback on every capture

---

## Requirements

**Python 3.11+** and the Obsidian **Local REST API** plugin. No other Python
packages are required.

**System dependencies (Debian/Ubuntu):**

| X11                                  | Wayland: GNOME        | Wayland: KDE Plasma | Wayland: Sway / Hyprland |
| ------------------------------------ | --------------------- | ------------------- | ------------------------ |
| `xclip`                              | `wl-clipboard`        | `wl-clipboard`      | `wl-clipboard`           |
| `flameshot` (recommended) or `scrot` | `gnome-screenshot`    | `kde-spectacle`     | `grim` + `slurp`         |
| `xdotool`                            | a GNOME extension ¹   | `kdotool` ²         | `hyprctl` or `swaymsg`   |
| `tesseract-ocr`                      | `tesseract-ocr`       | `tesseract-ocr`     | `tesseract-ocr`          |
| `libnotify-bin`                      | `libnotify-bin`       | `libnotify-bin`     | `libnotify-bin`          |

¹ GNOME has no built-in way to ask for the focused window's title. Install
[Focused Window D-Bus](https://extensions.gnome.org/extension/5592/focused-window-d-bus/)
or [Window Calls](https://extensions.gnome.org/extension/4724/window-calls/).
Without one, only XWayland windows get a title.
² [kdotool](https://github.com/jinliu/kdotool) is not packaged in Debian/Ubuntu;
install it with `cargo install kdotool`.

```bash
# X11
sudo apt install xclip flameshot tesseract-ocr libnotify-bin xdotool

# Wayland — GNOME
sudo apt install wl-clipboard gnome-screenshot tesseract-ocr libnotify-bin

# Wayland — KDE Plasma
sudo apt install wl-clipboard kde-spectacle tesseract-ocr libnotify-bin

# Wayland — Sway / Hyprland
sudo apt install wl-clipboard grim slurp tesseract-ocr libnotify-bin
```

---

## Installation

**Option A — uv (recommended)**

```bash
uv tool install .                 # isolated install, on PATH
uv tool install '.[image]'        # + Pillow: webp/jpeg, better OCR on dark mode
```

**Option B — pip**

```bash
pip install .                     # or: pip install '.[image]'
```

**Option C — `.deb`** (tiny; pulls system tools via apt; registers the browser extension host)

```bash
scripts/build-deb.sh                                  # → dist/obsidian-clipper_<ver>_all.deb
sudo apt install ./dist/obsidian-clipper_*.deb        # installs + recommended tools
```

Verify:

```bash
obsidian-clipper --version    # obsidian-clipper 1.0.5
```

---

## Quick Start

**1. Set up Obsidian** — install & enable the **Local REST API** community
plugin, then copy its **API Key**.

**2. Configure**

```bash
obsidian-clipper --setup   # API key, paths, trusts the plugin's TLS cert, tests the connection
```

**3. Capture**

```bash
obsidian-clipper        # highlight text, then run
obsidian-clipper -s     # select a screen area → OCR → save
```

---

## Browser extension

```bash
obsidian-clipper --install-extension   # then: chrome://extensions → Developer mode → Load unpacked
```

Select text → toolbar button, **Alt+Shift+O**, or right-click → *Clip to Obsidian*.
See [the manual](docs/manual.md#browser-extension-chrome--chromium--brave).

---

## Usage

```bash
# Text + auto citation
obsidian-clipper

# Screenshot + OCR + citation
obsidian-clipper -s

# Clipboard instead of primary selection (handy on Wayland)
obsidian-clipper --selection clipboard

# Append to a specific note (.md targets are appended to)
obsidian-clipper -n "Journal.md"

# One note per source, named after its title
obsidian-clipper -n "Clipped/{title}.md"

# A new note per capture instead
obsidian-clipper -n "Clippings/"      # or: --new-note

# Use the research profile (auto-tags, OCR, append mode)
obsidian-clipper --profile research

# Append to today's daily note
obsidian-clipper --daily

# German OCR on a screenshot
obsidian-clipper -s --ocr-lang deu

# Interactive note picker (fzf / rofi)
obsidian-clipper --pick

# Custom template
obsidian-clipper --template "{{#if citation}}*{{citation}}*\n{{/if}}{{text}}"

# Annotate before saving (flameshot)
obsidian-clipper -s --annotate

# Preview without saving
obsidian-clipper --dry-run
```

---

## Global Shortcuts

| Action                      | Shortcut     | Command               |
| --------------------------- | ------------ | --------------------- |
| Capture text + citation     | `Ctrl+Alt+C` | `obsidian-clipper`    |
| Screenshot + OCR + citation | `Ctrl+Alt+S` | `obsidian-clipper -s` |

```bash
obsidian-clipper --install-shortcuts     # undo: --uninstall-shortcuts
```

On GNOME (X11 or Wayland) this registers both shortcuts. It skips any key that
is already taken and tells you which shortcut owns it. On KDE Plasma, Sway and
Hyprland it prints the exact lines or steps for your desktop. Details are in
the [manual](docs/manual.md#keyboard-shortcuts).

---

## Configuration

Set via environment variables or `.env` files. Precedence: real environment >
`~/.config/obsidian-clipper/.env` > `./.env`. See the
[manual](docs/manual.md#configuration) for full detail.

| Variable                  | Default                      | Description                                  |
| ------------------------- | ---------------------------- | -------------------------------------------- |
| `OBSIDIAN_API_KEY`        | —                            | API key (**required**)                       |
| `OBSIDIAN_BASE_URL`       | `https://127.0.0.1:27124`    | API base URL                                 |
| `OBSIDIAN_DEFAULT_NOTE`   | `00-Inbox/Quick Captures.md` | Default target (`.md` → append, `dir/` → new notes) |
| `OBSIDIAN_ATTACHMENT_DIR` | `Attachments/`               | Directory for uploaded images                |
| `OBSIDIAN_VERIFY_SSL`     | `true`                       | `true`, `false`, or a path to a trusted cert (set by `--setup`) |
| `OBSIDIAN_TIMEOUT`        | `10`                         | API request timeout (seconds)                |
| `OBSIDIAN_OCR_LANGUAGE`   | `eng`                        | Tesseract OCR language (`eng+deu` supported) |
| `OBSIDIAN_OCR_PSM`        | auto                         | Pin Tesseract page-segmentation mode (auto = try 3 and 6, keep best) |
| `LOG_FILE`                | —                            | Optional rotating log file                   |
| `LOG_FORMAT`              | `text`                       | `json` for structured logs                   |

Interactive setup: `obsidian-clipper --setup`

---

## Built-in Profiles

| Profile    | Tags              | Target                      | OCR | Append |
| ---------- | ----------------- | --------------------------- | --- | ------ |
| `research` | research, reading | `00-Inbox/Research Note.md` | yes | yes    |
| `quick`    | quick-capture     | `00-Inbox/`                 | no  | no     |
| `code`     | code, snippet     | `Code Snippets/`            | no  | no     |
| `web`      | web, article      | `Web Clippings/`            | yes | no     |

Define your own in `~/.config/obsidian-clipper/profiles.toml` — see
[Capture Profiles](docs/manual.md#capture-profiles).

---

## Project Structure

```
obsidian_clipper/
├── __init__.py            # Public API exports
├── _version.py            # Version
├── config.py              # Config, profiles, vaults
├── exceptions.py          # Exception hierarchy
├── capture/
│   ├── citation.py        # Citation parsing (PDF/EPUB/browser/editors)
│   ├── screenshot.py      # Screenshot capture + OCR
│   └── text.py            # Selection + active-window title
├── cli/
│   ├── args.py            # Argument parsing
│   ├── main.py            # Entry point / orchestration
│   └── setup.py           # Interactive --setup wizard
├── obsidian/
│   └── api.py             # REST API client (stdlib http.client + ssl)
├── workflow/
│   ├── capture.py         # Capture session preparation + save
│   ├── queue.py           # Offline queue for when Obsidian is closed
│   └── session.py         # Session data + markdown rendering
└── utils/
    ├── command.py         # Safe subprocess execution
    ├── logging.py         # Text / JSON logging with rotation
    ├── notification.py    # Desktop notifications
    └── platform.py        # Display-server detection, XDG paths
```

---

## Development

```bash
uv sync --all-extras
uv run pytest                       # 400+ tests
uv run ruff check . && uv run ruff format --check . && uv run mypy obsidian_clipper
```

See [Development](docs/manual.md#development) and the
[Python API reference](docs/manual.md#python-api-reference).

---

## License

[MIT](LICENSE) © Meeran E Mandhini
