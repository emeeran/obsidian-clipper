"""Main CLI entry point."""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from pathlib import Path

from ..capture import SourceType
from ..config import Config, get_config, get_profile, get_vault_config
from ..exceptions import (
    APIConnectionError,
    ClipperError,
    ConfigurationError,
    ScreenshotCancelled,
)
from ..obsidian import ObsidianClient
from ..utils import notify_error, notify_success
from ..utils.command import run_command_safely
from ..utils.platform import detect_display_server
from ..workflow import (
    CaptureSession,
    enqueue,
    flush_queue,
    prepare_capture_session,
    process_and_save_content,
    upload_screenshot,
)
from .args import parse_args, setup_logging

logger = logging.getLogger(__name__)

TITLE = "Obsidian Capture"


def _load_config(args: argparse.Namespace) -> Config:
    return get_vault_config(args.vault) if args.vault else get_config()


def validate_config(config: Config, vault: str | None = None) -> None:
    """Raise ConfigurationError if *config* is unusable."""
    errors = config.validate()
    if errors:
        for error in errors:
            logger.error("Configuration error: %s", error)
        where = f"Vault '{vault}' config" if vault else "Configuration"
        raise ConfigurationError(
            f"{where} is invalid: {'; '.join(errors)}\n"
            "Run `obsidian-clipper --setup` for guided setup."
        )


def _apply_profile(args: argparse.Namespace) -> None:
    """Apply a capture profile without overriding explicit CLI arguments."""
    profile = get_profile(args.profile)
    if args.tags is None and "tags" in profile:
        args.tags = profile["tags"]
    if args.note is None and "note" in profile:
        args.note = profile["note"]
    if profile.get("ocr") is False:
        args.no_ocr = True
    if profile.get("append") is True:
        args.append = True


def _pick_note(client: ObsidianClient) -> str | None:
    """Pick a target note interactively with fzf or rofi."""
    notes = client.list_notes()
    if not notes:
        logger.warning("No markdown files found in vault")
        return None
    note_list = "\n".join(notes)
    for picker_cmd in (
        ["fzf", "--prompt", "Select note: "],
        ["rofi", "-dmenu", "-p", "Note"],
    ):
        try:
            result = run_command_safely(picker_cmd, input_text=note_list, timeout=60)
        except (subprocess.SubprocessError, OSError) as e:
            logger.debug("Note picker %s unavailable/failed: %s", picker_cmd[0], e)
            continue
        if result.returncode == 0 and result.stdout.strip():
            return str(result.stdout.strip())
        return None  # picker ran and the user cancelled
    logger.warning("No note picker available (install fzf or rofi)")
    return None


def _validate_session(session: CaptureSession, args: argparse.Namespace) -> str | None:
    """Return an error message if the session has nothing worth saving."""
    if (
        session.citation
        and session.citation.source_type in (SourceType.PDF, SourceType.EPUB)
        and not session.citation.page
    ):
        return "Page number is required for PDF/EPUB citations."

    if args.screenshot and not session.screenshot_path and not session.ocr_text:
        return "Screenshot captured no image. Retake the screenshot."

    if not args.screenshot and not session.text:
        msg = "No text selected. Highlight text before pressing the shortcut."
        if detect_display_server() == "unknown":
            msg += " (No display server detected — capture won't work over plain SSH.)"
        return msg
    return None


def _cleanup_session(session: CaptureSession | None) -> None:
    """Remove the session's temporary screenshot, if any."""
    if session is not None and session.screenshot_path is not None:
        session.screenshot_path.unlink(missing_ok=True)


def _success_message(session: CaptureSession, destination: str = "") -> str:
    parts: list[str] = [f'"{session.get_preview(60)}"']
    if session.screenshot_success:
        parts.append("screenshot")
    if session.ocr_text:
        parts.append("OCR")
    if session.citation:
        parts.append(
            f"from {session.citation.source or session.citation.source_type.value}"
        )
    msg = "Captured " + " + ".join(parts) + destination
    if session.screenshot_path and not session.screenshot_success:
        msg += "\n⚠ Screenshot upload failed — see logs."
    return msg


def _save(
    session: CaptureSession,
    client: ObsidianClient,
    args: argparse.Namespace,
    target_dir: str,
) -> int:
    """Save the session to Obsidian and notify. Raises APIConnectionError if offline."""
    if args.daily:
        upload_screenshot(session, client)
        content = session.to_markdown(include_frontmatter=False)
        if not client.append_periodic_note("daily", "\n" + content):
            notify_error("Obsidian Capture Failed", "Failed to append to daily note.")
            return 1
        notify_success(TITLE, _success_message(session, " to daily note"))
        return 0

    if not process_and_save_content(session, client, target_dir, append=args.append):
        notify_error(
            "Obsidian Capture Failed", "Failed to save note. Run with -v for details."
        )
        return 1
    destination = target_dir if args.append else session.get_note_filename(target_dir)
    if args.open:
        client.open_note(destination)
    notify_success(TITLE, _success_message(session, f" → {destination}"))
    return 0


def _queue(
    session: CaptureSession, args: argparse.Namespace, target_dir: str, err: Exception
) -> int:
    """Store the capture for later delivery when Obsidian is unreachable."""
    logger.warning("Obsidian unreachable, queuing capture: %s", err)
    mode = "daily" if args.daily else "append" if args.append else "create"
    try:
        enqueue(session, mode, target_dir)
    except OSError as e:
        notify_error(
            "Obsidian Capture Failed",
            f"Obsidian is unreachable and queuing failed: {e}",
        )
        return 1
    notify_success(
        TITLE,
        "Obsidian isn't reachable — capture queued.\n"
        "It will be saved after your next capture with Obsidian running.",
    )
    return 0


def _run(args: argparse.Namespace, prepared: CaptureSession | None = None) -> int:
    """Capture (or use the *prepared* session, e.g. from the browser) and save it."""
    if args.profile:
        try:
            _apply_profile(args)
        except ValueError as e:  # unknown profile
            print(f"Error: {e}", file=sys.stderr)
            return 1

    session: CaptureSession | None = None
    try:
        config = _load_config(args)

        if args.dry_run:  # no API access needed
            session = prepared or prepare_capture_session(args, config)
            error = _validate_session(session, args)
            if error:
                print(f"Error: {error}", file=sys.stderr)
                return 1
            print(session.to_markdown())
            return 0

        validate_config(config, args.vault)
        target_dir = args.note or config.default_note

        with ObsidianClient(config) as client:
            if args.pick:
                picked = _pick_note(client)
                if picked is None:
                    notify_error(TITLE, "Note picker cancelled or unavailable.")
                    return 1
                target_dir = picked

            # A .md target names one note: append to it. --new-note instead
            # creates a separate note per capture in that note's folder.
            if target_dir.endswith(".md"):
                if args.new_note:
                    parent = str(Path(target_dir).parent)
                    target_dir = "" if parent == "." else parent
                else:
                    args.append = True
            if (
                args.note
                and not args.append
                and "/" not in args.note
                and not args.note.endswith(".md")
            ):
                logger.info(
                    "Note path %r has no '/' or '.md' — treating it as a folder.",
                    args.note,
                )

            session = prepared or prepare_capture_session(args, config)
            error = _validate_session(session, args)
            if error:
                notify_error("Obsidian Capture Failed", error)
                return 1
            # e.g. "Clipped/{title}.md": one note per source, appended to.
            target_dir = session.expand_target(target_dir)

            try:
                code = _save(session, client, args, target_dir)
            except APIConnectionError as e:
                return _queue(session, args, target_dir, e)

            if code == 0:
                try:
                    delivered = flush_queue(client)
                except ClipperError as e:
                    logger.warning("Could not deliver queued captures: %s", e)
                    delivered = 0
                if delivered:
                    notify_success(TITLE, f"Delivered {delivered} queued capture(s).")
            return code

    except ScreenshotCancelled:
        logger.info("Screenshot cancelled by user")
        return 1
    except ConfigurationError as e:
        notify_error("Configuration Error", str(e))
        return 1
    except ClipperError as e:
        notify_error("Capture Error", str(e))
        logger.error("Capture error: %s", e)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception:
        notify_error(
            "Unexpected Error", "An internal error occurred. Check logs for details."
        )
        logger.exception("Unexpected error")
        return 1
    finally:
        _cleanup_session(session)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code."""
    argv = sys.argv[1:] if argv is None else argv
    # Chrome starts native messaging hosts with the caller's origin as argv[1].
    if argv and argv[0].startswith("chrome-extension://"):
        from .native_host import run_host

        return run_host()

    args = parse_args(argv)
    setup_logging(verbose=args.verbose, debug=args.debug)
    if args.setup:
        from .setup import run_setup

        return run_setup()
    if args.install_extension:
        from .native_host import install_extension

        return install_extension()
    if args.install_shortcuts or args.uninstall_shortcuts:
        from . import shortcuts

        if args.uninstall_shortcuts:
            return shortcuts.uninstall_shortcuts()
        return shortcuts.install_shortcuts()
    return _run(args)


if __name__ == "__main__":
    sys.exit(main())
