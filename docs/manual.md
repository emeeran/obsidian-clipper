# Obsidian Clipper — User Manual

> Complete reference for Obsidian Clipper v1.0.5

Obsidian Clipper is a Linux command-line tool that captures content —
highlighted text, screenshots, and OCR-extracted text — and saves it directly to
your Obsidian vault using the [Local REST API](https://github.com/cpbotha/obsidian-local-rest-api)
plugin. It automatically detects your active window to build citations from PDF
readers, EPUB readers, browsers, and code editors.

---

## Table of Contents

- [Introduction](#introduction)
- [Installation](#installation)
- [Obsidian Setup](#obsidian-setup)
- [Configuration](#configuration)
- [Capture Modes](#capture-modes)
- [Citation Detection](#citation-detection)
- [Capture Profiles](#capture-profiles)
- [Multi-Vault Support](#multi-vault-support)
- [Browser Extension](#browser-extension-chrome--chromium--brave)
- [Template System](#template-system)
- [CLI Reference](#cli-reference)
- [Output Format](#output-format)
- [Fallbacks & Resilience](#fallbacks--resilience)
- [Packaging & Deployment](#packaging--deployment)
- [Keyboard Shortcuts](#keyboard-shortcuts)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Python API Reference](#python-api-reference)

---

## Introduction

### How a capture works

1. Highlight text in any application (or skip this for screenshots).
2. Press your keyboard shortcut (e.g. `Ctrl+Alt+C`).
3. Obsidian Clipper reads the selection, detects the source window, and builds a citation.
4. Content is formatted as an Obsidian callout block and saved to your vault.
5. A desktop notification confirms the capture.

### Design principles

- **Fast** — runs in your graphical session; text and citation detection happen concurrently.
- **Secure** — path-traversal protection on every API path, no shell injection (all subprocess
  calls use arg lists), API keys kept in the environment.
- **Resilient** — captures made while Obsidian is closed are queued locally and delivered
  automatically; actionable errors (e.g. when no display server is detected).
- **Lightweight** — no required Python dependencies (stdlib only); Pillow is an optional extra.

---

## Installation

### Requirements

- **Python 3.11+** (no other Python packages required)
- The Obsidian **Local REST API** community plugin
- A handful of system tools, depending on your display server

### System dependencies (Debian/Ubuntu)

**X11 (most desktops):**

```bash
sudo apt install xclip flameshot tesseract-ocr libnotify-bin xdotool
```

| Package | Purpose |
|---------|---------|
| `xclip` | Read the primary selection (highlighted text) |
| `flameshot` | Screenshot capture with annotation (recommended) |
| `scrot` | Alternative, simpler screenshot tool |
| `xdotool` | Detect the active window title |
| `tesseract-ocr` | OCR text extraction |
| `libnotify-bin` | Desktop notifications (`notify-send`) |

**Wayland (Sway, Hyprland, etc.):**

```bash
sudo apt install wl-clipboard grim slurp tesseract-ocr libnotify-bin
```

| Package | Purpose |
|---------|---------|
| `wl-clipboard` | Read clipboard / primary selection (`wl-paste`) |
| `grim` | Screenshot capture |
| `slurp` | Area selection for `grim` |
| `tesseract-ocr` | OCR text extraction |
| `libnotify-bin` | Desktop notifications |

Window-title detection on Wayland additionally requires your compositor's tool:
`hyprctl` (Hyprland) or `swaymsg` (Sway).

**Wayland — GNOME:**

```bash
sudo apt install wl-clipboard gnome-screenshot tesseract-ocr libnotify-bin
```

`grim` does not work on GNOME. Screenshots use `gnome-screenshot -a`, with
`flameshot` as a fallback. GNOME has no built-in way to query the focused
window, so window titles need one of these Shell extensions:
[Focused Window D-Bus](https://extensions.gnome.org/extension/5592/focused-window-d-bus/)
or [Window Calls](https://extensions.gnome.org/extension/4724/window-calls/).
They are read via `gdbus`. Without either, only XWayland windows get a title
(via `xdotool`).

**Wayland — KDE Plasma:**

```bash
sudo apt install wl-clipboard kde-spectacle tesseract-ocr libnotify-bin
cargo install kdotool   # window titles; not packaged in Debian/Ubuntu
```

Screenshots use `spectacle --region`, with `flameshot` as a fallback.

### Python package

```bash
# Using uv (recommended)
uv pip install .

# Using pip
pip install .

# Optional: webp/jpeg screenshots and better OCR on dark-mode screenshots
pip install '.[image]'
```

For a stable, isolated install that puts `obsidian-clipper` on `PATH`:

```bash
uv tool install .     # or: pipx install .
```

### Verify

```bash
obsidian-clipper --version
# obsidian-clipper 1.0.5
```

---

## Obsidian Setup

### 1. Install the Local REST API plugin

1. Obsidian → **Settings → Community plugins**
2. Browse and install **Local REST API**
3. Enable the plugin

### 2. Copy your API key

1. **Settings → Community plugins → Local REST API**
2. Copy the **API Key** shown in the settings

### 3. Run the setup wizard

```bash
obsidian-clipper --setup
```

It asks for the API key, base URL, default note and attachment folder, offers
to download and trust the plugin's self-signed TLS certificate, tests the
connection, and saves everything to `~/.config/obsidian-clipper/.env` (mode
`0600`). Existing settings in that file are kept.

Prefer editing by hand? `cp .env.example ~/.config/obsidian-clipper/.env`.

### 4. Preview a capture

```bash
obsidian-clipper --dry-run
```

Prints the markdown a capture would produce, without contacting Obsidian.

---

## Configuration

All configuration is done via environment variables or `.env` files.

### Environment variables

| Variable | Type | Default | Description |
|----------|------|---------|-------------|
| `OBSIDIAN_API_KEY` | string | — | **Required.** Local REST API key (hex string, 10+ chars). |
| `OBSIDIAN_BASE_URL` | string | `https://127.0.0.1:27124` | API base URL. Must start with `http://` or `https://`. |
| `OBSIDIAN_DEFAULT_NOTE` | string | `00-Inbox/Quick Captures.md` | Default target: a `.md` note is appended to; a folder (ending `/`) gets a new note per capture. May contain `{title}` / `{date}`. |
| `OBSIDIAN_ATTACHMENT_DIR` | string | `Attachments/` | Directory for uploaded images. |
| `OBSIDIAN_VERIFY_SSL` | bool / path | `true` | `true` verifies against system CAs; a **path to a certificate file** trusts that cert (what `--setup` configures for the plugin's self-signed cert); `false` disables verification. |
| `OBSIDIAN_TIMEOUT` | int | `10` | API request timeout (seconds). |
| `OBSIDIAN_OCR_LANGUAGE` | string | `eng` | Tesseract language code. Supports combos: `eng+deu`. |
| `OBSIDIAN_OCR_PSM` | int | auto | Pin Tesseract page-segmentation mode (e.g. `6`). Default tries 3 and 6, keeping the higher-confidence result. |
| `LOG_FILE` | path | — | Optional log file (rotated, 5 MB × 3). |
| `LOG_FORMAT` | string | `text` | Set to `json` for structured JSON log lines. |

> **Log level** is controlled by the `--verbose` (INFO) and `--debug` (DEBUG)
> flags, not an env var. The console default is `WARNING`; a `LOG_FILE` always
> records at least `INFO`.

### Config file locations

Precedence, highest first (a value set earlier is never overridden):

1. Real environment variables
2. `$XDG_CONFIG_HOME/obsidian-clipper/.env` (default `~/.config/obsidian-clipper/.env`)
3. `.env` in the current working directory

### Example `.env`

```bash
# Required
OBSIDIAN_API_KEY=a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4

# Connection
OBSIDIAN_BASE_URL=https://127.0.0.1:27124
OBSIDIAN_VERIFY_SSL=~/.config/obsidian-clipper/obsidian.crt
OBSIDIAN_TIMEOUT=15

# Targets
OBSIDIAN_DEFAULT_NOTE=00-Inbox/Quick Captures.md
OBSIDIAN_ATTACHMENT_DIR=Attachments/

# OCR
OBSIDIAN_OCR_LANGUAGE=eng

# Logging
LOG_FILE=/tmp/obsidian-clipper.log
LOG_FORMAT=text
```

### Setup wizard

```bash
obsidian-clipper --setup      # --config-ui still works as an alias
```

Plain terminal prompts (no extra dependencies). Only the keys it asks about are
updated; everything else in the `.env` is preserved. Saved files are mode `0600`.

### Validation rules

- **API key** — required, must be hexadecimal, ≥ 10 characters
- **Base URL** — required, must start with `http://` or `https://`
- **Timeout** — must be a positive integer
- **Certificate** — if `OBSIDIAN_VERIFY_SSL` is a path, the file must exist

---

## Capture Modes

### Text capture (default)

Reads currently highlighted text and saves it with an auto-detected citation.

```bash
obsidian-clipper
```

**How it works:**

1. Reads the selection via `xclip` (X11) or `wl-paste` (Wayland)
2. Detects the active window title to build a citation
3. Formats the result as an Obsidian callout block
4. Saves (creates a new note or appends — see [CLI Reference](#cli-reference))

Steps 1 and 2 run **concurrently** to minimise latency.

### Selection source — `--selection`

By default the clipper reads the **primary selection** (what you highlight with
the mouse). Many Wayland applications never populate the primary selection; use
`--selection clipboard` to read the clipboard instead.

```bash
obsidian-clipper                        # primary selection (default)
obsidian-clipper --selection clipboard  # clipboard (Ctrl+C content)
```

| Selection | X11 tool | Wayland tool |
|-----------|----------|--------------|
| `primary` (default) | `xclip -selection primary` | `wl-paste -p` |
| `clipboard` | `xclip -selection clipboard` | `wl-paste` |

### Screenshot capture — `-s`

Captures a screen area, optionally runs OCR, uploads the image, and embeds it.

```bash
obsidian-clipper -s
```

**How it works:**

1. Captures the active window title *before* the screenshot tool grabs focus.
2. Launches your screenshot tool (`flameshot`, `gnome-screenshot`, `spectacle`, `grim`+`slurp`, or `scrot`).
3. You select an area on screen.
4. If OCR is on, Tesseract extracts text from the image.
5. The image is converted if `--image-format` asks for it, then uploaded.

Pressing **Esc** cancels cleanly — no second selection tool is launched and
nothing is saved.

**Screenshot tools:**

| Tool | Display server | Features |
|------|---------------|----------|
| `flameshot` | X11 | Area selection, annotation, GUI editor |
| `scrot` | X11 | Simple area selection |
| `grim` + `slurp` | Wayland (Sway, Hyprland, wlroots) | Area selection |
| `gnome-screenshot` | GNOME (X11 or Wayland) | Area selection |
| `spectacle` | KDE Plasma (X11 or Wayland) | Region selection |

Auto-detection picks the order from the session: `gnome-screenshot` → `flameshot`
on GNOME Wayland, `spectacle` → `flameshot` on KDE Wayland, `grim` → `flameshot`
on other Wayland compositors, and `flameshot` → `grim` → `scrot` on X11. It moves
on only when a tool is missing or fails; pressing Esc cancels the capture. Override it:

```bash
obsidian-clipper -s --screenshot-tool grim
```

### OCR

OCR runs automatically on screenshots (on by default).

```bash
obsidian-clipper -s              # OCR on (default)
obsidian-clipper -s --no-ocr     # OCR off
obsidian-clipper -s --ocr-lang deu        # German
obsidian-clipper -s --ocr-lang eng+deu    # Multi-language
```

Tesseract runs page-segmentation modes 3 and 6 in parallel and keeps the more
confident result. With the optional Pillow extra, the image is also
pre-processed (grayscale, contrast, dark-mode inversion) for better accuracy.

The OCR language must match an installed Tesseract pack:

```bash
sudo apt install tesseract-ocr-deu tesseract-ocr-fra
tesseract --list-langs          # verify installed languages
```

### Annotation — `--annotate`

Opens the screenshot in Flameshot's editor before saving (requires flameshot):

```bash
obsidian-clipper -s --annotate
```

### Image format & quality

```bash
obsidian-clipper -s --image-format webp --image-quality 80
obsidian-clipper -s --image-format jpeg --image-quality 90
```

`webp` and `jpeg` need the optional Pillow extra (`pip install
'obsidian-clipper[image]'`); without it the screenshot is kept as PNG and a
warning is logged.

| Format | Default quality | Notes |
|--------|----------------|-------|
| `png` (default) | lossless | Best for text screenshots; uploaded as captured |
| `webp` | 85 | Strong compression, smaller files (uploaded as `image/webp`) |
| `jpeg` | 85 | Smallest files, lossy |

### Append vs. create — `--new-note`

The target decides. A target ending in `.md` names a note, and each capture is
appended to it; the note is created if it doesn't exist. A folder target
(ending in `/`) gets a new note per capture. To get a new note per capture
next to a `.md` target instead, pass `--new-note`:

```bash
obsidian-clipper -n "Journal.md"              # append to Journal.md
obsidian-clipper -n "Clippings/"              # new note in Clippings/
obsidian-clipper --new-note                   # new note in the default note's folder
```

The success notification shows where the capture went.

#### One note per source — `{title}`

A target may contain `{title}` (the source's title: page, PDF or window,
falling back to the start of the text) and `{date}` (`YYYY-MM-DD`):

```bash
# .env
OBSIDIAN_DEFAULT_NOTE=00-Inbox/00-Transit/clipped/{title}.md
```

The first clip from a source creates `clipped/<title>.md`, and later clips from
the same source are appended to it. Characters that can't go in a filename or
that break Obsidian links (`/ : # ^ [ ] | ? *` …) are replaced, and titles are
capped at 100 characters.

### Daily / periodic notes — `--daily`

Appends the capture to today's **daily note** via the periodic-notes API
(requires Obsidian's **Daily notes** core plugin, or the **Periodic Notes**
community plugin):

```bash
obsidian-clipper --daily
```


### Open after capture — `--open`

Open the created/appended note in Obsidian immediately:

```bash
obsidian-clipper -n "Inbox/Note.md" --open
```

### Interactive note picker — `--pick`

Choose the target note interactively with `fzf` (or `rofi` as fallback):

```bash
obsidian-clipper --pick
```

The picker lists every `.md` note in your vault (one search request).

### Preview without saving — `--dry-run`

Prints the markdown that *would* be saved, then exits. No API key or running
Obsidian is needed:

```bash
obsidian-clipper --dry-run
```

---

## Citation Detection

Obsidian Clipper reads the active window title and parses it to build a citation.
The source type drives auto-tagging (`pdf`+`research`, `epub`+`reading`,
`web`+`article`).

### Supported PDF readers

| Reader | Window-title format |
|--------|-------------------|
| Evince | `Document.pdf — Page 42` |
| Zathura | `Document.pdf (42/100)` |
| Okular | `Doc.pdf : Page 42 - Okular` · `Title — Page 42 — Okular` |
| Atril / Xreader / MuPDF / Acrobat / Foxit | Recognised via the `.pdf` extension + page number |
| Generic | Any window containing `.pdf` with a page number |

### Supported EPUB readers

| Reader | Notes |
|--------|-------|
| Foliate · Calibre · Thorium · FBReader · Atril · Xreader · MuPDF | Title + page extraction |
| Generic | Any window containing `.epub` with a page number |

### Supported browsers

`Chrome` · `Chromium` · `Firefox` · `Edge` · `Brave` · `Vivaldi` — detected as
`Page Title — Browser`.

### Supported editors / IDEs

`VSCode`, JetBrains IDEs (IntelliJ, PyCharm, WebStorm, …), Sublime Text, TeXstudio,
Zotero, and LibreOffice (Writer/Calc/Impress/Draw/Math/Base) are recognised.
A generic `filename.ext - Project` fallback covers many other editors.

### Page-number formats recognised

`page 42` · `p. 42` · `pg. 42` · `(42/100)` · `42/100` · `42 of 100`

### Hotkey focus recovery

When triggered via a global hotkey, focus can briefly jump to a transient window
(Flameshot's launcher, GNOME Shell). The clipper retries citation detection up
to **6 times** with a 0.12 s delay so focus returns to the original window before
parsing. Titles from Flameshot / GNOME Shell / the clipper itself are ignored.

### Citation fallback

If no structured citation is parsed but a window title is available, the title is
used as a best-effort citation (source type `unknown`). If the title can't be
parsed at all, the capture still saves — just without a citation.

---

## Capture Profiles

Profiles are presets bundling tags, target note, OCR, and append mode behind one
flag.

### Built-in profiles

| Profile | Tags | Target | OCR | Append |
|---------|------|--------|-----|--------|
| `research` | research, reading | `00-Inbox/Research Note.md` | on | yes |
| `quick` | quick-capture | `00-Inbox/` | off | no |
| `code` | code, snippet | `Code Snippets/` | off | no |
| `web` | web, article | `Web Clippings/` | on | no |

```bash
obsidian-clipper --profile research        # OCR + append + tags
obsidian-clipper -s --profile web          # web clipping with OCR
obsidian-clipper --profile quick           # fast text capture, no OCR
```

Explicit CLI flags always override the profile.

### User-defined profiles

Define your own profiles in `~/.config/obsidian-clipper/profiles.toml`:

```toml
[recipes]
tags = "cooking,recipes"
note = "30-Recipes/Inbox/"
ocr = true
append = false

[meetings]
tags = "work,meeting-notes"
note = "Work/Meetings.md"
ocr = false
append = true
```

Then use them like the built-ins:

```bash
obsidian-clipper --profile recipes
```

### Per-profile environment overrides

Override any field via env vars of the form
`OBSIDIAN_PROFILE_{NAME}_{FIELD}` (field lowercase: `tags`, `note`, `ocr`,
`append`):

```bash
OBSIDIAN_PROFILE_RESEARCH_TAGS="ml,papers" \
OBSIDIAN_PROFILE_RESEARCH_NOTE="Research/ML Papers.md" \
obsidian-clipper --profile research
```

---

## Multi-Vault Support

Configure vault-specific settings with a `OBSIDIAN_{VAULT}_*` prefix. Any field
not set for the vault falls back to the global default.

```bash
# Work vault
OBSIDIAN_WORK_API_KEY=abc123...
OBSIDIAN_WORK_BASE_URL=https://127.0.0.1:27124

# Personal vault
OBSIDIAN_PERSONAL_API_KEY=def456...
OBSIDIAN_PERSONAL_BASE_URL=https://127.0.0.1:27125
```

```bash
obsidian-clipper --vault work                    # capture to "work" vault
obsidian-clipper --vault personal --profile research -s
```

---

## Browser Extension (Chrome / Chromium / Brave)

Clips the selection **with the page's real URL** — window titles alone never
include it. The extension hands the clip to `obsidian-clipper` through Chrome
native messaging, so captures use your normal config, desktop notifications
and the offline queue.

**Install** (once, after installing the `.deb` or `uv tool install .`):

```bash
obsidian-clipper --install-extension
```

This registers the native host for every Chromium-based browser it finds under
`~/.config` (the `.deb` also registers it system-wide for Chrome and Chromium)
and opens `chrome://extensions`. There: enable **Developer mode** → **Load
unpacked** → choose the folder it prints (`/usr/share/obsidian-clipper/chrome-extension`
for the `.deb`). The extension ID is always `jnolbkfdldehbipfckoemnoenfkjfonb`.

**Use:** select text, then click the toolbar button, press **Alt+Shift+O**, or
right-click → **Clip to Obsidian** / **Clip to today's daily note**. With nothing
selected, the page is clipped as a link. The toolbar badge shows ✓ or ! (hover
for the reason).

Notes include the URL in the frontmatter (`source:`), as a link on the callout
title, and in the citation (`Retrieved …, from <url>`); the citation's container
is the site (e.g. `nature.com`).

The extension needs your config in `~/.config/obsidian-clipper/.env` (run
`obsidian-clipper --setup`) — the browser doesn't start the host in your project
directory.

---

## Template System

Customise the capture body with templates. A template is resolved in this order:

1. **`@path`** — if it starts with `@`, the rest is a file path to read.
2. **Named** — if it contains no `{{`, the clipper looks for
   `~/.config/obsidian-clipper/templates/<name>.md`.
3. **Inline** — otherwise the string is used verbatim.

```bash
obsidian-clipper --template "@~/templates/research.md"   # from file
obsidian-clipper --template research                     # named (templates/research.md)
obsidian-clipper --template "{{text}}"                   # inline
```

### Placeholders

| Placeholder | Value |
|-------------|-------|
| `{{text}}` | Captured selected text |
| `{{ocr}}` | OCR text from the screenshot |
| `{{citation}}` | Formatted citation string |
| `{{timestamp}}` | Full timestamp (`2024-01-15 10:30:00`) |
| `{{date}}` | Date (`2024-01-15`) |
| `{{time}}` | Time (`10:30:00`) |
| `{{tags}}` | Comma-separated tags |
| `{{source}}` | Source application (e.g. `Chrome`, `Evince`) |
| `{{source_type}}` | `pdf` · `epub` · `browser` · `unknown` |

### Conditionals & loops

| Block | Behaviour |
|-------|-----------|
| `{{#if field}}…{{/if}}` | Include when `field` is truthy |
| `{{#unless field}}…{{/unless}}` | Include when `field` is falsy |
| `{{#each tags}}…{{this}}…{{/each}}` | Iterate over tags |

### Examples

**Research note with citation:**

```bash
obsidian-clipper --template "{{#if citation}}Source: {{citation}}\n{{/if}}{{text}}\n\nCaptured: {{date}} at {{time}}"
```

**Per-tag list:**

```bash
obsidian-clipper --template "{{text}}\n\n{{#each tags}}- {{this}}\n{{/each}}"
```

**OCR-focused (screenshot):**

```bash
obsidian-clipper -s --template "{{#if ocr}}## OCR\n{{ocr}}{{/if}}{{#if text}}\n## Notes\n{{text}}{{/if}}"
```

---

## CLI Reference

### Flags

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--screenshot` | `-s` | flag | off | Capture a screenshot (in addition to / instead of text) |
| `--no-ocr` | | flag | off | Skip OCR (OCR is on by default) |
| `--selection` | | choice | `primary` | Text source: `primary` or `clipboard` |
| `--note PATH` | `-n` | string | config | Target note / directory |
| `--tags TAGS` | `-t` | string | — | Comma-separated tags |
| `--template TMPL` | | string | — | Inline / named / `@file` template |
| `--ocr-lang LANG` | | string | config | Tesseract language code |
| `--image-format` | | choice | `png` | `png` · `webp` · `jpeg` (webp/jpeg need Pillow) |
| `--image-quality` | | int | `85` | Image quality (1–100) |
| `--screenshot-tool` | | choice | `auto` | `auto` · `flameshot` · `gnome-screenshot` · `spectacle` · `grim` · `scrot` |
| `--profile NAME` | `-p` | string | — | Use a capture profile |
| `--append` | `-a` | flag | off | Append to the target note (default for `.md` targets) |
| `--new-note` | | flag | off | New note per capture, in the folder of a `.md` target |
| `--annotate` | | flag | off | Open in the Flameshot editor first |
| `--daily` | | flag | off | Append to today's daily note |
| `--pick` | | flag | off | Interactive note picker (`fzf`/`rofi`) |
| `--open` | | flag | off | Open the note in Obsidian after saving |
| `--vault NAME` | | string | — | Use a named vault config |
| `--dry-run` | | flag | off | Preview as markdown without saving |
| `--setup` | | flag | off | Interactive setup wizard (alias: `--config-ui`) |
| `--install-extension` | | flag | off | Register the browser extension's native host |
| `--verbose` | `-v` | flag | off | INFO-level console logging |
| `--debug` | | flag | off | DEBUG-level logging |
| `--log-file PATH` | | path | — | Write logs to a file (rotated) |
| `--json-logs` | | flag | off | Emit structured JSON log lines |
| `--version` | | — | — | Show version |
| `--help` | `-h` | — | — | Show help |

### Note-target resolution

- A path ending in `.md` → that note; captures are **appended** (it's created if
  missing). With `--new-note`, a new note is created in its folder instead.
- A path ending in `/` → a directory; a new note is created inside it.
- A bare name without `/` or `.md` → treated as a directory (a hint is logged).

### Examples

```bash
obsidian-clipper                              # text + citation → default note
obsidian-clipper -n "Research/ML.md"          # append to a specific note
obsidian-clipper -n "Clippings/"              # new note per capture in a folder
obsidian-clipper -s                           # screenshot + OCR + citation
obsidian-clipper -s --no-ocr                  # screenshot only
obsidian-clipper -s --annotate --image-format webp
obsidian-clipper --profile research           # preset
obsidian-clipper --vault work --daily         # daily note in a vault
obsidian-clipper --pick                       # choose target with fzf
obsidian-clipper --dry-run                    # preview
obsidian-clipper --debug --json-logs --log-file /tmp/clipper.log
```

### Exit codes

| Code | Meaning |
|------|---------|
| `0` | Success (including a capture queued because Obsidian was unreachable) |
| `1` | Error (no content, validation/capture error, cancelled screenshot) |
| `130` | Interrupted (`Ctrl+C`) |

---

## Output Format

### Text capture

```markdown
---
tags:
  - research
  - pdf
---

### 2024-01-15

> [!quote] — Book.pdf, p.42 · Evince
>
> The captured text appears here
>
```

### Screenshot capture

```markdown
---
tags:
  - web
  - article
---

### 2024-01-15

> [!image] — Page Title · Chrome
>
> ![[Attachments/capture_20240115_abc123.png]]
>
```

### Frontmatter

YAML frontmatter with tags is added when **creating** new notes (not when
appending). Tags come from:

1. The `--tags` flag or profile
2. Auto-tags derived from the citation's source type

### File naming

When the target is a directory, a new note is named from a content preview plus a
6-character hash of the content and timestamp, so capturing the same text twice
creates two notes. Characters that break wikilinks (`# ^ [ ] |`) are removed:

```
00-Inbox/Captured text preview a1b2c3.md
```

---

## Fallbacks & Resilience

### Offline queue

If Obsidian isn't running (connection refused), the capture — including its
screenshot — is saved to `$XDG_STATE_HOME/obsidian-clipper/queue/` (default
`~/.local/state/obsidian-clipper/queue/`) and you get a "capture queued"
notification. After the next successful capture, queued entries are delivered
oldest-first to their original destination (new note, appended note, or daily
note). Connection-refused fails immediately, so this takes well under a second.

### No-display detection

If no X11/Wayland display server is detected (e.g. you're on a plain SSH
session), the "no text selected" error message includes a hint explaining that
capture requires a graphical session.

### Transport-level retries

Idempotent requests (`GET`/`PUT`) are retried twice on `429`/`5xx` or a dropped
keep-alive connection. Appends (`POST`) are never retried, so content is never
duplicated. Citation detection retries to survive hotkey focus jitter.

---

## Packaging & Deployment

### Self-contained `.deb`

Build a small `.deb` (the app has no required Python dependencies), with system
capture tools pulled in automatically:

```bash
scripts/build-deb.sh
# → dist/obsidian-clipper_<version>_all.deb

sudo apt install ./dist/obsidian-clipper_*.deb   # installs + Recommends (xclip, flameshot, …)
```

- **Architecture:** `all` (pure Python, nothing compiled bundled) — any arch, any
  system Python ≥ 3.11.
- **Hard runtime dep:** `python3 (>= 3.11)` only.
- **Recommends:** `xclip`, `wl-clipboard`, `tesseract-ocr`, `libnotify-bin`, `xdotool`,
  `flameshot`, `python3-pil` (webp/jpeg + better OCR).
- **Suggests:** `grim`, `slurp`, `scrot`, `gnome-screenshot`, `kde-spectacle`, `fzf | rofi`.
- **Desktop integration:** an *Obsidian Clipper* launcher in the app menu
  (`/usr/share/applications/obsidian-clipper.desktop`). Right-click it for
  **Screenshot + OCR**, **Capture Clipboard** and **Install Keyboard
  Shortcuts**. Icons are installed under `/usr/share/icons/hicolor/`.
- **Clean builds:** `scripts/build-deb.sh` removes `build/`, `*.egg-info` and
  any older `dist/obsidian-clipper_*.deb` before building.

The installed `/usr/bin/obsidian-clipper` wrapper execs the bundled module, so
keyboard shortcuts just call `obsidian-clipper`.

### Distribution to others

For sharing with other users, publish to PyPI (`uv build` → `twine upload`) so
they can install with `uv tool install obsidian-clipper`. The `.deb` is the
lowest-friction option for Debian/Ubuntu users since `apt` resolves the system
dependencies automatically.

---

## Keyboard Shortcuts

Register the default shortcuts (text `Ctrl+Alt+C`, screenshot `Ctrl+Alt+S`):

```bash
obsidian-clipper --install-shortcuts
obsidian-clipper --uninstall-shortcuts   # remove them again
```

Shortcuts run the absolute path of the `obsidian-clipper` that registered them,
so they work even when the desktop's `$PATH` lacks `~/.local/bin`. Re-run the
command if you move the install.

### GNOME (X11 / Wayland)

`--install-shortcuts` adds two entries under Settings → Keyboard → Custom
Shortcuts (`obsidian-clipper-text`, `obsidian-clipper-screenshot`). Your other
custom shortcuts are left alone. Before binding a key it checks GNOME's
built-in shortcuts and your own; if the key is taken, that shortcut is skipped
and the owner is named. Re-running it is safe. To change a key, edit it in
Settings.

To do it by hand, note that GNOME only honours entries listed in
`custom-keybindings`, so the path has to be appended there as well:

```bash
S=org.gnome.settings-daemon.plugins.media-keys
P=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/obsidian-clipper-text/
gsettings set $S.custom-keybinding:$P name 'Obsidian Clipper: capture text'
gsettings set $S.custom-keybinding:$P command 'obsidian-clipper'
gsettings set $S.custom-keybinding:$P binding '<Primary><Alt>c'
# append $P to the existing list (don't replace it):
gsettings get $S custom-keybindings   # e.g. ['/…/custom0/']
gsettings set $S custom-keybindings "['/…/custom0/', '$P']"
```

### KDE Plasma (X11 / Wayland)

System Settings → Keyboard → Shortcuts → **Add New → Command or Script**. Add
`obsidian-clipper` on `Ctrl+Alt+C` and `obsidian-clipper -s` on `Ctrl+Alt+S`.
`--install-shortcuts` prints these commands with the full path.

### Sway

```
# ~/.config/sway/config
bindsym Ctrl+Alt+c exec obsidian-clipper
bindsym Ctrl+Alt+s exec obsidian-clipper -s
```

### Hyprland

```
# ~/.config/hypr/hyprland.conf
bind = CTRL_ALT, c, exec, obsidian-clipper
bind = CTRL_ALT, s, exec, obsidian-clipper -s
```

---

## Troubleshooting

### "Cannot connect to Obsidian at …"

- Ensure Obsidian is running and the **Local REST API** plugin is enabled.
- Check your API key in `.env`.
- Verify the base URL matches the plugin settings (default `https://127.0.0.1:27124`).
- "TLS certificate verification failed": run `obsidian-clipper --setup` and accept
  the certificate download (or set `OBSIDIAN_VERIFY_SSL` to the cert's path, or
  `false` as a last resort).
- If Obsidian simply isn't running, captures are queued and delivered later
  (see [Offline queue](#offline-queue)).

### "No text selected"

- Highlight text before pressing the shortcut, **or** use `--selection clipboard`
  if your app doesn't set the primary selection (common on Wayland).
- If the message adds "(No display server detected…)", you're likely on a plain
  SSH session — run the clipper from inside your graphical session.

### OCR not working

- Verify Tesseract: `tesseract --version`
- Check installed languages: `tesseract --list-langs`
- Try a language explicitly: `obsidian-clipper -s --ocr-lang eng`
- Run with debug: `obsidian-clipper -s --debug`

### Screenshot tool not found / blank screenshots

- Verify the tool is installed and on `PATH`.
- Force a tool: `obsidian-clipper -s --screenshot-tool flameshot`
- Pressing Esc in the selection tool cancels the capture; nothing is saved.

### Citation not detected

- Make sure the source window is focused when you trigger the capture.
- The window title must contain the filename or a recognised pattern.
- Run with `--debug` to see the detected window title.

### Getting more detail

```bash
obsidian-clipper --debug                              # console debug output
obsidian-clipper --debug --log-file /tmp/clipper.log  # debug to a file
obsidian-clipper --debug --json-logs                  # structured JSON logs
```

---

## Development

### Setup

```bash
uv sync --all-extras          # dev tools + the optional Pillow extra
```

### Tests

```bash
uv run pytest                              # all tests
uv run pytest -m "not integration"        # skip live-API tests
uv run pytest --cov=obsidian_clipper --cov-report=html
OBSIDIAN_API_KEY=your_key uv run pytest -m integration   # live-API tests
```

### Code quality

```bash
uv run ruff check .          # lint (includes import sorting)
uv run ruff format .         # format
uv run mypy obsidian_clipper # type check
```

### CI

The GitHub Actions pipeline (`.github/workflows/ci.yml`) runs on every push/PR:

1. **Lint & format** — ruff
2. **Type check** — mypy
3. **Tests** — Python 3.11–3.13, `-m "not integration"`, coverage ≥ 85%

---

## Python API Reference

Obsidian Clipper is primarily a CLI; the supported library surface is small:

```python
from obsidian_clipper import ObsidianClient, Config, get_config, set_config
from obsidian_clipper import ClipperError, APIConnectionError  # etc.
```

### `ObsidianClient`

Stdlib (`http.client` + `ssl`) client for the Local REST API; one keep-alive
connection per client.

```python
config = Config(api_key="your_key", _loaded=True)   # _loaded=True: skip env/.env loading

with ObsidianClient(config) as client:
    client.check_connection()                         # → bool
    client.server_status()                            # → dict (incl. "authenticated")
    client.list_notes()                               # → list[str] (all .md paths)
    client.create_note("Notes/New.md", "# Hello")     # → bool
    client.ensure_note_exists("Notes/Log.md")         # → bool (creates if missing)
    client.append_to_note("Notes/Log.md", "more")     # → bool
    client.upload_image("/tmp/shot.png", "shot.png")  # → bool
    client.append_periodic_note("daily", "- item")    # → bool
    client.open_note("Notes/New.md")                  # → bool
```

Write methods raise `APIConnectionError` when Obsidian is unreachable (so callers
can queue), and return `False` for other failures (HTTP errors, timeouts).
Every vault path is validated against traversal (`PathSecurityError`).

### `Config`

```python
config = get_config()                       # global singleton (env + .env files)
config.load(prefix="work")                  # apply OBSIDIAN_WORK_* overrides
errors = config.validate()                  # → list[str] (empty if valid)
set_config(config)
```

### Exceptions

All errors derive from `ClipperError` (keyword arguments are kept in `.context`):

| Exception | Raised when |
|-----------|-------------|
| `ConfigurationError` | Config is invalid/missing |
| `APIConnectionError` | Can't reach the Local REST API |
| `APIRequestError` | A request failed (timeout, protocol error) |
| `CaptureError` | Content capture failed |
| `ScreenshotError` | Screenshot capture failed |
| `ScreenshotCancelled` | The user pressed Esc during selection |
| `OCRError` | OCR processing failed |
| `PathSecurityError` | A path failed security validation |

---

*Obsidian Clipper is MIT-licensed. See [LICENSE](../LICENSE) and the
[README](../README.md).*
