"""Chrome native messaging host and extension installer.

The browser extension (``obsidian_clipper/chrome_extension``) sends
``{"type": "clip", "text", "title", "url", "browser", "daily"}``; the host saves
it through the same path as the CLI (config, notifications, offline queue) and
answers ``{"ok": bool, "message": str}``.

Wire format (Chrome native messaging): each message is a 4-byte native-endian
length followed by that many bytes of UTF-8 JSON, on stdin/stdout.
"""

from __future__ import annotations

import json
import logging
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import urlsplit

from .._version import __version__
from ..capture import Citation, SourceType
from ..workflow import CaptureSession

logger = logging.getLogger(__name__)

HOST_NAME = "com.obsidian_clipper.host"
# Stable because chrome_extension/manifest.json pins the extension's public key.
EXTENSION_ID = "jnolbkfdldehbipfckoemnoenfkjfonb"
EXTENSION_DIR = Path(__file__).resolve().parent.parent / "chrome_extension"
_MAX_INCOMING = 8 * 1024 * 1024

# Per-user browser config dirs (under ~/.config) that read NativeMessagingHosts/.
_BROWSER_DIRS = {
    "google-chrome": "Google Chrome",
    "google-chrome-beta": "Google Chrome Beta",
    "google-chrome-unstable": "Google Chrome Dev",
    "chromium": "Chromium",
    "BraveSoftware/Brave-Browser": "Brave",
    "microsoft-edge": "Microsoft Edge",
    "vivaldi": "Vivaldi",
}


# -- protocol -------------------------------------------------------------------


def read_message(stream: BinaryIO) -> dict[str, Any] | None:
    """Read one message; None at end of input."""
    header = stream.read(4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("=I", header)
    if length > _MAX_INCOMING:
        raise ValueError(f"message too large ({length} bytes)")
    data = json.loads(stream.read(length).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("message must be a JSON object")
    return data


def write_message(stream: BinaryIO, message: dict[str, Any]) -> None:
    data = json.dumps(message, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("=I", len(data)) + data)
    stream.flush()


# -- handling -------------------------------------------------------------------


def _one_line(value: Any, limit: int = 2000) -> str:
    """Collapse whitespace (no markdown/frontmatter breakouts) and cap length."""
    return " ".join(str(value or "").split())[:limit]


def session_from_message(message: dict[str, Any]) -> CaptureSession:
    """Build a capture session from a browser clip request."""
    url = _one_line(message.get("url"))
    title = _one_line(message.get("title")) or url
    text = str(message.get("text") or "").strip()
    if not text and url:
        text = f"[{title}]({url})"  # nothing selected: clip the page as a link
    # The site (e.g. "nature.com") is the citation's container, not the browser.
    site = (urlsplit(url).hostname or "").removeprefix("www.") if url else ""
    citation = Citation(
        title=title,
        url=url or None,
        source=site or _one_line(message.get("browser"), 60) or "Browser",
        source_type=SourceType.BROWSER,
    )
    return CaptureSession(text=text, citation=citation)


def handle(message: dict[str, Any]) -> dict[str, Any]:
    kind = message.get("type")
    if kind == "ping":
        return {"ok": True, "version": __version__}
    if kind != "clip":
        return {"ok": False, "message": f"Unknown request type: {kind!r}"}

    from .args import parse_args
    from .main import _run

    args = parse_args(["--daily"] if message.get("daily") else [])
    session = session_from_message(message)
    if _run(args, prepared=session) == 0:
        where = "today's daily note" if message.get("daily") else "Obsidian"
        return {"ok": True, "message": f"Clipped to {where}"}
    return {"ok": False, "message": "Capture failed — see the desktop notification"}


def run_host(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    """Serve messages until the browser closes the pipe."""
    from ..utils.logging import setup_logging

    setup_logging()  # stderr only: stdout carries the protocol
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    real_stdout, sys.stdout = sys.stdout, sys.stderr  # stray prints can't corrupt it
    try:
        while True:
            try:
                message = read_message(stdin)
            except (ValueError, UnicodeDecodeError) as e:
                write_message(stdout, {"ok": False, "message": f"Bad request: {e}"})
                return 1
            if message is None:
                return 0
            try:
                response = handle(message)
            except Exception:
                logger.exception("Native host failed")
                response = {"ok": False, "message": "Internal error — see logs"}
            write_message(stdout, response)
    finally:
        sys.stdout = real_stdout


# -- installation ---------------------------------------------------------------


def host_manifest(executable: str) -> dict[str, Any]:
    """Native messaging host manifest pointing at *executable*."""
    return {
        "name": HOST_NAME,
        "description": "Obsidian Clipper",
        "path": executable,
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
    }


def _host_executable() -> str | None:
    """Absolute path of the installed ``obsidian-clipper`` command."""
    candidate = Path(sys.argv[0])
    if candidate.name == "obsidian-clipper" and candidate.is_file():
        return str(candidate.resolve())
    return shutil.which("obsidian-clipper")


def install_extension(home: Path | None = None, launch: bool = True) -> int:
    """Register the native host for each installed browser and explain loading."""
    executable = _host_executable()
    if executable is None:
        print(
            "obsidian-clipper is not installed on PATH. Install it first "
            "(the .deb, or `uv tool install .`), then re-run this command.",
            file=sys.stderr,
        )
        return 1

    config = (home or Path.home()) / ".config"
    registered = []
    for rel, name in _BROWSER_DIRS.items():
        browser_dir = config / rel
        if not browser_dir.is_dir():
            continue
        target = browser_dir / "NativeMessagingHosts" / f"{HOST_NAME}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(host_manifest(executable), indent=2) + "\n")
        registered.append(name)

    if registered:
        print(f"✓ Native host registered for: {', '.join(registered)}")
    else:
        print("No Chromium-based browser profile found under ~/.config.")
    print(
        "\nLoad the extension once (Chrome keeps it across restarts):\n"
        "  1. Open chrome://extensions and turn on 'Developer mode' (top right)\n"
        "  2. Click 'Load unpacked' and choose:\n"
        f"       {EXTENSION_DIR}\n"
        f"  3. Check the ID is {EXTENSION_ID}\n"
        "\nThen select text and click the toolbar button, right-click → "
        "'Clip to Obsidian', or press Alt+Shift+O."
    )
    if launch:
        for browser in (
            "google-chrome",
            "chromium",
            "chromium-browser",
            "brave-browser",
        ):
            path = shutil.which(browser)
            if path:
                subprocess.Popen(  # detached: don't wait for the browser
                    [path, "chrome://extensions"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                break
    return 0
