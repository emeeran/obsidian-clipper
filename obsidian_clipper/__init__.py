"""Obsidian Clipper - capture text, screenshots and OCR to Obsidian.

Primarily a CLI (``obsidian-clipper``). The small public API:

    from obsidian_clipper import ObsidianClient

    with ObsidianClient() as client:
        client.append_to_note("Notes.md", "> captured text\\n")
"""

from __future__ import annotations

from ._version import __version__
from .config import Config, get_config, set_config
from .exceptions import (
    APIConnectionError,
    APIRequestError,
    CaptureError,
    ClipperError,
    ConfigurationError,
    OCRError,
    PathSecurityError,
    ScreenshotCancelled,
    ScreenshotError,
)
from .obsidian import ObsidianClient

__all__ = [
    "__version__",
    "Config",
    "get_config",
    "set_config",
    "ObsidianClient",
    "ClipperError",
    "ConfigurationError",
    "APIConnectionError",
    "APIRequestError",
    "CaptureError",
    "ScreenshotError",
    "ScreenshotCancelled",
    "OCRError",
    "PathSecurityError",
]
