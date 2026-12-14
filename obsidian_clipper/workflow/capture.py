"""Capture workflow: collect content into a session and save it."""

from __future__ import annotations

import argparse
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..capture import (
    Citation,
    ScreenshotCapture,
    SourceType,
    get_active_window_title,
    get_citation,
    get_selected_text,
    parse_citation_from_window_title,
)
from ..config import Config, get_config
from ..obsidian import ObsidianClient
from .session import CaptureSession

logger = logging.getLogger(__name__)


def _get_fallback_citation(pre_capture_title: str) -> Citation | None:
    """Use the raw window title as a last-resort citation."""
    fallback_title = pre_capture_title.strip() or get_active_window_title().strip()
    if not fallback_title:
        return None
    return Citation(
        title=fallback_title, source="Window", source_type=SourceType.UNKNOWN
    )


def _optimize_screenshot(
    image_path: Path, img_format: str = "png", quality: int = 85
) -> Path:
    """Convert the screenshot to webp/jpeg (needs the optional Pillow extra).

    PNG — the capture tools' native output — is returned untouched.
    """
    fmt = img_format.lower()
    if fmt == "png":
        return image_path
    try:
        from PIL import Image
    except ImportError:
        logger.warning(
            "--image-format %s needs Pillow (pip install 'obsidian-clipper[image]'); keeping PNG",
            fmt,
        )
        return image_path

    out_path = image_path.with_suffix(".jpg" if fmt == "jpeg" else f".{fmt}")
    try:
        with Image.open(image_path) as img:
            converted = (
                img.convert("RGB")
                if img.mode in ("RGBA", "P") and fmt == "jpeg"
                else img
            )
            converted.save(out_path, format=fmt.upper(), quality=quality)
    except Exception as e:
        logger.warning("Image conversion failed, keeping PNG: %s", e)
        out_path.unlink(missing_ok=True)
        return image_path
    image_path.unlink(missing_ok=True)
    return out_path


def _capture_screenshot_session(
    session: CaptureSession, args: argparse.Namespace, config: Config
) -> None:
    """Capture a screenshot (+ OCR) and a citation into *session*.

    Raises:
        ScreenshotCancelled: The user dismissed the selection.
    """
    # Title before the screenshot UI steals focus.
    pre_capture_window_title = get_active_window_title()
    session.citation = parse_citation_from_window_title(pre_capture_window_title)

    capture = ScreenshotCapture(
        tool=args.screenshot_tool,
        ocr_language=args.ocr_lang or config.ocr_language,
        ocr_psm=config.ocr_psm,
        perform_ocr=not args.no_ocr,
        annotate=getattr(args, "annotate", False),
    )
    screenshot_path, ocr_text = capture.capture()
    if screenshot_path:
        screenshot_path = _optimize_screenshot(
            screenshot_path, img_format=args.image_format, quality=args.image_quality
        )
        session.screenshot_path = screenshot_path
        session.ocr_text = ocr_text
        session.img_filename = screenshot_path.name

    if session.citation is None:
        session.citation = get_citation() or _get_fallback_citation(
            pre_capture_window_title
        )


def prepare_capture_session(
    args: argparse.Namespace, config: Config | None = None
) -> CaptureSession:
    """Collect selected text or a screenshot, plus a citation, into a session."""
    session = CaptureSession()
    if args.tags:
        session.tags = [t.strip() for t in args.tags.split(",") if t.strip()]
    session.template = args.template

    if not args.screenshot:
        # Selection read and citation detection (which may retry for ~0.6s)
        # are independent, so run them concurrently.
        selection = getattr(args, "selection", "primary") or "primary"
        with ThreadPoolExecutor(max_workers=2) as executor:
            text_future = executor.submit(get_selected_text, selection)
            citation_future = executor.submit(get_citation)
            session.text = text_future.result()
            session.citation = citation_future.result()
        return session

    _capture_screenshot_session(session, args, config or get_config())
    return session


def upload_screenshot(session: CaptureSession, client: ObsidianClient) -> bool:
    """Upload the session's screenshot; sets ``session.screenshot_success``.

    The temp file is left in place (the caller cleans it up), so a capture
    that can't reach Obsidian can still be queued with its image.

    Raises:
        APIConnectionError: Obsidian is unreachable.
    """
    if not (session.screenshot_path and session.img_filename):
        return False
    session.screenshot_success = client.upload_image(
        session.screenshot_path, session.img_filename
    )
    return session.screenshot_success


def process_and_save_content(
    session: CaptureSession,
    client: ObsidianClient,
    target_dir: str = "",
    append: bool = False,
) -> bool:
    """Upload any screenshot, then create a new note or append to *target_dir*.

    Raises:
        APIConnectionError: Obsidian is unreachable.
    """
    upload_screenshot(session, client)
    content = session.to_markdown(include_frontmatter=not append)

    if append:
        if not client.ensure_note_exists(target_dir):
            logger.error("Failed to ensure note exists: %s", target_dir)
            return False
        return client.append_to_note(target_dir, "\n" + content)

    note_path = session.get_note_filename(target_dir)
    logger.debug("Creating note: %s (%d chars)", note_path, len(content))
    return client.create_note(note_path, content)
