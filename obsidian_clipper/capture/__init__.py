"""Capture module: selected text, screenshots/OCR, and citations."""

from .citation import (
    Citation,
    SourceType,
    get_citation,
    parse_citation_from_window_title,
)
from .screenshot import ScreenshotCapture, ocr_image, take_screenshot
from .text import get_active_window_title, get_selected_text

__all__ = [
    "Citation",
    "SourceType",
    "ScreenshotCapture",
    "get_active_window_title",
    "get_citation",
    "get_selected_text",
    "ocr_image",
    "parse_citation_from_window_title",
    "take_screenshot",
]
