"""Interactive first-time setup (stdlib only; replaces the old textual TUI)."""

from __future__ import annotations

import getpass
import os
import ssl
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from ..config import (
    DEFAULT_ATTACHMENT_DIR,
    DEFAULT_BASE_URL,
    DEFAULT_NOTE,
    Config,
    parse_verify,
    read_env_file,
)
from ..exceptions import ClipperError
from ..obsidian import ObsidianClient
from ..utils.platform import config_dir

Prompt = Callable[[str], str]


def write_env_file(path: Path, updates: dict[str, str]) -> None:
    """Merge *updates* into the .env at *path*, keeping other keys and comments.

    Written atomically with mode 0600 (the file holds the API key).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    remaining = dict(updates)
    out: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip().removeprefix("export ").strip()
        if "=" in line and not line.lstrip().startswith("#") and key in remaining:
            out.append(f"{key}={remaining.pop(key)}")
        else:
            out.append(line)
    out.extend(f"{k}={v}" for k, v in remaining.items())

    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def fetch_certificate(base_url: str, dest: Path) -> Path:
    """Download the server's self-signed TLS certificate (PEM) to *dest*."""
    parts = urlsplit(base_url)
    pem = ssl.get_server_certificate(
        (parts.hostname or "127.0.0.1", parts.port or 443), timeout=5
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(pem, encoding="ascii")
    return dest


def _ask(prompt: Prompt, label: str, current: str) -> str:
    answer = prompt(f"{label} [{current}]: ").strip()
    return answer or current


def run_setup(
    prompt: Prompt = input,
    secret_prompt: Prompt = getpass.getpass,
    env_path: Path | None = None,
) -> int:
    """Prompt for settings, test the connection, and save them to the .env."""
    env_path = env_path or config_dir() / ".env"
    existing = read_env_file(env_path)
    print(f"Obsidian Clipper setup — settings are saved to {env_path}\n")
    print("Find the API key in Obsidian: Settings → Local REST API.")

    current_key = existing.get("OBSIDIAN_API_KEY", "")
    hint = " (Enter keeps current)" if current_key else ""
    api_key = secret_prompt(f"API key{hint}: ").strip() or current_key
    base_url = _ask(
        prompt, "Base URL", existing.get("OBSIDIAN_BASE_URL", DEFAULT_BASE_URL)
    )
    default_note = _ask(
        prompt,
        "Default note or folder",
        existing.get("OBSIDIAN_DEFAULT_NOTE", DEFAULT_NOTE),
    )
    attachment_dir = _ask(
        prompt,
        "Attachment folder",
        existing.get("OBSIDIAN_ATTACHMENT_DIR", DEFAULT_ATTACHMENT_DIR),
    )
    updates = {
        "OBSIDIAN_API_KEY": api_key,
        "OBSIDIAN_BASE_URL": base_url.rstrip("/"),
        "OBSIDIAN_DEFAULT_NOTE": default_note,
        "OBSIDIAN_ATTACHMENT_DIR": attachment_dir,
    }

    config = Config(
        api_key=api_key,
        base_url=updates["OBSIDIAN_BASE_URL"],
        verify_ssl=parse_verify(existing.get("OBSIDIAN_VERIFY_SSL")),
        _loaded=True,
    )
    errors = config.validate()
    if errors:
        print("\n".join(f"  ✗ {e}" for e in errors))
        if prompt("Save anyway? [y/N]: ").strip().lower() != "y":
            return 1
    else:
        if base_url.startswith("https://") and config.verify_ssl is True:
            answer = (
                prompt(
                    "The Local REST API uses a self-signed certificate. "
                    "Download and trust it? [Y/n]: "
                )
                .strip()
                .lower()
            )
            if answer in ("", "y", "yes"):
                try:
                    cert = fetch_certificate(base_url, config_dir() / "obsidian.crt")
                    updates["OBSIDIAN_VERIFY_SSL"] = str(cert)
                    config.verify_ssl = str(cert)
                    print(f"  ✓ Certificate saved to {cert}")
                except OSError as e:
                    print(
                        f"  ✗ Could not fetch certificate (is Obsidian running?): {e}"
                    )
        _report_connection(config)

    write_env_file(env_path, updates)
    print(f"\nSaved {env_path}")
    return 0


def _report_connection(config: Config) -> None:
    try:
        with ObsidianClient(config) as client:
            status = client.server_status()
    except ClipperError as e:
        print(f"  ✗ Connection test failed: {e}")
        return
    if status.get("authenticated") is False:
        print("  ✗ Connected, but the API key was rejected.")
    else:
        print("  ✓ Connected to Obsidian.")
