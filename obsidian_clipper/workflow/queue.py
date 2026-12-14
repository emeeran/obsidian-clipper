"""Offline queue: keep captures made while Obsidian is unreachable.

Each entry is ``<id>.json`` (mode, target, content, image name) plus the
optional image file, stored in ``$XDG_STATE_HOME/obsidian-clipper/queue``.
Entries are delivered, oldest first, after the next successful capture.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import secrets
import shutil
from pathlib import Path

from ..exceptions import APIConnectionError
from ..obsidian import ObsidianClient
from ..utils.platform import state_dir
from .session import CaptureSession

logger = logging.getLogger(__name__)


def queue_dir() -> Path:
    return state_dir() / "queue"


def enqueue(session: CaptureSession, mode: str, target: str) -> Path:
    """Store a rendered capture for later delivery.

    Args:
        mode: "create" (target = directory), "append" (target = note) or "daily".
        target: Target directory or note path.
    """
    directory = queue_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    entry_id = (
        datetime.datetime.now().strftime("%Y%m%d%H%M%S") + "_" + secrets.token_hex(3)
    )

    image = None
    if (
        session.screenshot_path
        and session.img_filename
        and session.screenshot_path.exists()
    ):
        image = session.img_filename
        shutil.copy2(session.screenshot_path, directory / f"{entry_id}_{image}")
        session.screenshot_success = True  # render the embed; uploaded on delivery

    if mode == "create":
        target = session.get_note_filename(target)
    entry = {
        "mode": mode,
        "target": target,
        "content": session.to_markdown(include_frontmatter=mode == "create"),
        "image": image,
    }
    path = directory / f"{entry_id}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(entry, f, ensure_ascii=False)
    logger.info("Queued capture %s (%s -> %s)", path.name, mode, target)
    return path


def _deliver(client: ObsidianClient, entry: dict, image_path: Path | None) -> bool:
    if image_path is not None and not client.upload_image(image_path, entry["image"]):
        return False
    mode, target, content = entry["mode"], entry["target"], entry["content"]
    if mode == "create":
        return client.create_note(target, content)
    if mode == "append":
        return client.ensure_note_exists(target) and client.append_to_note(
            target, "\n" + content
        )
    if mode == "daily":
        return client.append_periodic_note("daily", "\n" + content)
    logger.error("Unknown queued mode %r; dropping entry", mode)
    return True


def flush_queue(client: ObsidianClient) -> int:
    """Deliver queued captures. Returns how many were delivered.

    Stops at the first connection failure; entries that fail for other
    reasons stay queued for the next run.
    """
    directory = queue_dir()
    if not directory.is_dir():
        return 0
    delivered = 0
    for path in sorted(directory.glob("*.json")):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.error("Unreadable queue entry %s: %s", path.name, e)
            continue
        image_path = (
            directory / f"{path.stem}_{entry['image']}" if entry.get("image") else None
        )
        try:
            ok = _deliver(client, entry, image_path)
        except APIConnectionError:
            break
        if not ok:
            logger.warning(
                "Could not deliver queued capture %s; will retry later", path.name
            )
            continue
        path.unlink(missing_ok=True)
        if image_path is not None:
            image_path.unlink(missing_ok=True)
        delivered += 1
    return delivered


def pending_count() -> int:
    directory = queue_dir()
    return len(list(directory.glob("*.json"))) if directory.is_dir() else 0
