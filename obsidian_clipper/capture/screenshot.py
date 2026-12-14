"""Screenshot and OCR capture utilities."""

from __future__ import annotations

import contextlib
import logging
import os
import secrets
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config import get_config
from ..exceptions import OCRError, ScreenshotCancelled, ScreenshotError
from ..utils.command import CommandError, run_command_safely
from ..utils.platform import detect_compositor, detect_display_server

logger = logging.getLogger(__name__)

_PNG_HEADER = b"\x89PNG\r\n\x1a\n"
_SELECT_TIMEOUT = 60  # seconds the user gets to select an area


def _nonempty(filepath: str | Path) -> bool:
    try:
        return Path(filepath).stat().st_size > 0
    except OSError:
        return False


def _wait_for_file(filepath: str | Path, timeout: float = 3.0) -> bool:
    """Poll (with backoff) until *filepath* exists and is non-empty."""
    deadline = time.monotonic() + timeout
    interval = 0.05
    while time.monotonic() < deadline:
        if _nonempty(filepath):
            return True
        time.sleep(interval)
        interval = min(interval * 1.5, 0.5)
    return _nonempty(filepath)


def _was_cancelled(result: subprocess.CompletedProcess) -> bool:
    """True if a selection tool exited because the user aborted it."""
    if result.returncode == 0 and result.stdout:
        return False
    err = (
        result.stderr
        if isinstance(result.stderr, str)
        else (result.stderr or b"").decode(errors="replace")
    )
    return any(word in err.lower() for word in ("abort", "cancel"))


# -- individual tools ---------------------------------------------------------
# Each returns True on success, False if the tool is missing or failed, and
# raises ScreenshotCancelled if the user dismissed the selection — so auto mode
# never pops up a second selection UI after the user pressed Esc.


def _capture_with_flameshot_raw(filepath: str) -> bool:
    """Flameshot area selection streamed as raw PNG on stdout."""
    try:
        result = run_command_safely(
            ["flameshot", "gui", "--raw", "--accept-on-select"],
            timeout=_SELECT_TIMEOUT,
            text=False,
        )
    except (CommandError, subprocess.SubprocessError, OSError):
        return False
    if _was_cancelled(result):
        raise ScreenshotCancelled("Screenshot cancelled")
    if result.returncode != 0 or not result.stdout.startswith(_PNG_HEADER):
        return False
    with open(filepath, "wb") as output:
        output.write(result.stdout)
    return _nonempty(filepath)


def _save_clipboard_image(filepath: str) -> bool:
    """Save PNG image data from the clipboard into *filepath*."""
    try:
        result = run_command_safely(
            ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"],
            timeout=5,
            text=False,
        )
    except (CommandError, subprocess.SubprocessError, OSError):
        return False
    if result.returncode != 0 or not result.stdout.startswith(_PNG_HEADER):
        return False
    with open(filepath, "wb") as output:
        output.write(result.stdout)
    return True


def _capture_with_flameshot(filepath: str, annotate: bool = False) -> bool:
    """Capture with Flameshot (X11).

    Tries the fast raw-PNG mode first; with *annotate*, opens the full editor
    instead (no auto-accept, so the user can draw before saving).
    """
    if not annotate and _capture_with_flameshot_raw(filepath):
        return True
    try:
        result = run_command_safely(
            ["flameshot", "gui", "-p", filepath], timeout=_SELECT_TIMEOUT
        )
    except (CommandError, subprocess.SubprocessError, OSError):
        return False
    if _was_cancelled(result):
        raise ScreenshotCancelled("Screenshot cancelled")
    if result.returncode != 0:
        return False
    # Some setups return before the file is written, or copy to clipboard instead.
    return _wait_for_file(filepath, timeout=3.0) or _save_clipboard_image(filepath)


def _capture_with_grim(filepath: str) -> bool:
    """Capture with slurp (area selection) + grim (Wayland)."""
    try:
        slurp = run_command_safely(["slurp"], timeout=_SELECT_TIMEOUT)
        if _was_cancelled(slurp):
            raise ScreenshotCancelled("Screenshot cancelled")
        if slurp.returncode != 0 or not slurp.stdout.strip():
            return False  # e.g. not a Wayland session
        grim = run_command_safely(
            ["grim", "-g", slurp.stdout.strip(), filepath], timeout=10
        )
    except (CommandError, subprocess.SubprocessError, OSError):
        return False
    return grim.returncode == 0 and _nonempty(filepath)


def _capture_with_scrot(filepath: str) -> bool:
    """Capture with scrot's interactive selection (X11 fallback)."""
    try:
        result = run_command_safely(
            ["scrot", "-s", "-o", filepath], timeout=_SELECT_TIMEOUT
        )
    except (CommandError, subprocess.SubprocessError, OSError):
        return False
    if _was_cancelled(result):
        raise ScreenshotCancelled("Screenshot cancelled")
    return result.returncode == 0 and _nonempty(filepath)


def _capture_with_desktop_tool(cmd: list[str], filepath: str) -> bool:
    """Run a desktop's own area-screenshot tool that writes to *filepath*.

    These tools exit 0 without writing a file when the user presses Esc, so
    a clean exit with no file counts as a cancel.
    """
    try:
        result = run_command_safely(cmd, timeout=_SELECT_TIMEOUT)
    except (CommandError, subprocess.SubprocessError, OSError):
        return False
    if _was_cancelled(result):
        raise ScreenshotCancelled("Screenshot cancelled")
    if result.returncode != 0:
        return False
    if _wait_for_file(filepath, timeout=1.0):
        return True
    raise ScreenshotCancelled("Screenshot cancelled")


def _capture_with_gnome_screenshot(filepath: str) -> bool:
    """Capture with gnome-screenshot's area selection (GNOME, X11 or Wayland)."""
    return _capture_with_desktop_tool(
        ["gnome-screenshot", "-a", "-f", filepath], filepath
    )


def _capture_with_spectacle(filepath: str) -> bool:
    """Capture with Spectacle's region selection (KDE, X11 or Wayland)."""
    return _capture_with_desktop_tool(
        ["spectacle", "--background", "--nonotify", "--region", "--output", filepath],
        filepath,
    )


_INSTALL_HINTS = {
    "flameshot": "Install: sudo apt install flameshot",
    "grim": "Install: sudo apt install grim slurp (wlroots Wayland: Sway, Hyprland…)",
    "scrot": "Install: sudo apt install scrot (X11 only)",
    "gnome-screenshot": "Install: sudo apt install gnome-screenshot (GNOME)",
    "spectacle": "Install: sudo apt install kde-spectacle (KDE)",
}

_WAYLAND_ORDER = {
    "gnome": ["gnome-screenshot", "flameshot"],
    "kde": ["spectacle", "flameshot"],
}


def take_screenshot(
    filepath: str | Path, tool: str = "auto", annotate: bool = False
) -> bool:
    """Capture a screen area to *filepath*.

    Raises:
        ScreenshotCancelled: The user dismissed the selection.
        ScreenshotError: No tool could capture.
    """
    path = str(filepath)
    tools = {
        "flameshot": lambda: _capture_with_flameshot(path, annotate=annotate),
        "grim": lambda: _capture_with_grim(path),
        "scrot": lambda: _capture_with_scrot(path),
        "gnome-screenshot": lambda: _capture_with_gnome_screenshot(path),
        "spectacle": lambda: _capture_with_spectacle(path),
    }
    if tool == "auto":
        display = detect_display_server()
        if display == "wayland":
            order = _WAYLAND_ORDER.get(detect_compositor() or "", ["grim", "flameshot"])
        else:
            order = ["flameshot", "grim", "scrot"]
        for name in order:
            if tools[name]():
                return True
        raise ScreenshotError(
            f"No compatible screenshot tool available (detected: {display}). "
            "Install one of: flameshot, gnome-screenshot (GNOME), "
            "spectacle (KDE), grim+slurp (Sway/Hyprland), scrot (X11)"
        )
    if tool not in tools:
        raise ScreenshotError(f"Unknown screenshot tool: {tool}")
    if not tools[tool]():
        raise ScreenshotError(f"{tool} capture failed. {_INSTALL_HINTS[tool]}")
    return True


# -- OCR ------------------------------------------------------------------------


def _preprocess_for_ocr(img_path: Path) -> Path:
    """Grayscale, auto-invert dark mode, boost contrast and sharpen.

    Returns a new temp image, or *img_path* unchanged if Pillow (optional
    ``image`` extra) is missing or processing fails.
    """
    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat
    except ImportError:
        return img_path

    try:
        with Image.open(img_path) as img:
            gray = img.convert("L")
            # Tesseract wants dark-on-light; invert dark-mode screenshots.
            # ponytail: whole-image mean decides — mixed images would need layout analysis.
            if ImageStat.Stat(gray).mean[0] < 128:
                gray = ImageOps.invert(gray)
            gray = ImageEnhance.Contrast(gray).enhance(1.5).filter(ImageFilter.SHARPEN)
            out_path = img_path.with_suffix(".ocr.png")
            gray.save(out_path, "PNG")
            return out_path
    except Exception as e:
        logger.debug("Image preprocessing failed, using original: %s", e)
        return img_path


def _tsv_to_text_conf(tsv: str) -> tuple[str, float]:
    """Parse tesseract TSV into (text, mean word confidence).

    Words (level 5) are grouped by block/paragraph/line in layout order; a
    blank line separates blocks. Empty and -1-confidence words are dropped.
    """
    line_words: dict[tuple[str, str, str], list[str]] = {}
    order: list[tuple[str, tuple[str, str, str]]] = []
    confs: list[float] = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        text = cols[11].strip()
        if not text or conf < 0:
            continue
        key = (cols[2], cols[3], cols[4])
        if key not in line_words:
            order.append((cols[2], key))
            line_words[key] = []
        line_words[key].append(text)
        confs.append(conf)

    if not order:
        return "", 0.0

    out: list[str] = []
    prev_block: str | None = None
    for block, key in order:
        if prev_block is not None and block != prev_block:
            out.append("")
        out.append(" ".join(line_words[key]))
        prev_block = block
    return "\n".join(out), sum(confs) / len(confs)


def _tesseract_tsv(ocr_path: Path, lang: str, psm: int) -> str:
    """Run tesseract once with TSV output for the given page segmentation mode."""
    cmd = ["tesseract", str(ocr_path), "stdout", "-l", lang, "--psm", str(psm), "tsv"]
    return str(run_command_safely(cmd, timeout=30, check=True).stdout)


def ocr_image(
    img_path: str | Path, language: str | None = None, psm: int | None = None
) -> str:
    """Layout-aware OCR with Tesseract.

    Without a pinned *psm*, runs PSM 3 (auto layout) and PSM 6 (uniform
    block — better for terminals/tables) in parallel and keeps the text with
    the higher mean word confidence.

    Raises:
        OCRError: Tesseract is missing or failed.
    """
    img_path = Path(img_path)
    if not img_path.exists():
        logger.warning("Image file not found: %s", img_path)
        return ""

    if language is None or psm is None:
        config = get_config()
        language = language or config.ocr_language
        psm = psm or config.ocr_psm

    ocr_path = _preprocess_for_ocr(img_path)
    candidates = [psm] if psm else [3, 6]
    try:
        with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
            tsvs = list(
                pool.map(lambda p: _tesseract_tsv(ocr_path, language, p), candidates)
            )
        best_text, best_conf = "", -1.0
        for mode, tsv in zip(candidates, tsvs, strict=True):
            text, conf = _tsv_to_text_conf(tsv)
            logger.debug("OCR psm %d: conf %.1f, %d chars", mode, conf, len(text))
            if conf > best_conf:
                best_text, best_conf = text, conf
        return best_text
    except FileNotFoundError:
        raise OCRError(
            "Tesseract not found. Install: sudo apt install tesseract-ocr"
        ) from None
    except Exception as e:  # OCR is best-effort; never crash the capture
        raise OCRError(f"OCR processing failed: {e}") from e
    finally:
        if ocr_path != img_path:
            ocr_path.unlink(missing_ok=True)


def create_temp_screenshot(prefix: str = "obsidian_capture") -> Path:
    """Return an unpredictable, not-yet-existing PNG path in a private directory.

    Uses ``$XDG_RUNTIME_DIR`` (per-user, mode 0700) when available, otherwise a
    fresh ``mkdtemp`` directory, so other users can't pre-create or symlink it.
    """
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    directory = (
        Path(runtime)
        if runtime and os.path.isdir(runtime)
        else Path(tempfile.mkdtemp())
    )
    return directory / f"{prefix}_{secrets.token_hex(6)}.png"


class ScreenshotCapture:
    """Screenshot capture with optional OCR."""

    def __init__(
        self,
        tool: str = "auto",
        ocr_language: str | None = None,
        perform_ocr: bool = True,
        annotate: bool = False,
        ocr_psm: int | None = None,
    ):
        self.tool = tool
        self.ocr_language = ocr_language
        self.ocr_psm = ocr_psm
        self.perform_ocr = perform_ocr
        self.annotate = annotate
        self._temp_file: Path | None = None

    def capture(self) -> tuple[Path | None, str]:
        """Capture a screenshot and optionally OCR it.

        Returns:
            (screenshot_path, ocr_text); path is None if capture failed.

        Raises:
            ScreenshotCancelled: The user dismissed the selection.
        """
        self._temp_file = create_temp_screenshot()
        try:
            take_screenshot(self._temp_file, self.tool, annotate=self.annotate)
        except ScreenshotCancelled:
            self.cleanup()
            raise
        except ScreenshotError as e:
            logger.warning("Screenshot capture failed: %s", e)
            self.cleanup()
            return None, ""

        ocr_text = ""
        if self.perform_ocr:
            try:
                ocr_text = ocr_image(self._temp_file, self.ocr_language, self.ocr_psm)
            except OCRError as e:
                # OCR is best-effort: keep the screenshot, log why text is missing.
                logger.warning("OCR failed for screenshot: %s", e)
        return self._temp_file, ocr_text

    def cleanup(self) -> None:
        """Remove the temporary screenshot file, if any."""
        if self._temp_file is not None:
            with contextlib.suppress(OSError):
                self._temp_file.unlink(missing_ok=True)
            self._temp_file = None

    def __enter__(self) -> ScreenshotCapture:
        return self

    def __exit__(self, *exc: object) -> None:
        self.cleanup()
