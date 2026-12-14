"""Custom exceptions for Obsidian Clipper."""

from __future__ import annotations

from typing import Any


class ClipperError(Exception):
    """Base exception. Keyword arguments are kept as ``context`` for diagnostics."""

    def __init__(self, message: str, **context: Any):
        super().__init__(message)
        self.message = message
        self.context = {k: v for k, v in context.items() if v is not None}

    def __str__(self) -> str:
        if self.context:
            context_str = ", ".join(f"{k}={v!r}" for k, v in self.context.items())
            return f"{self.message} ({context_str})"
        return self.message


class ConfigurationError(ClipperError):
    """Configuration is invalid or missing."""


class APIConnectionError(ClipperError):
    """The Obsidian Local REST API cannot be reached."""


class APIRequestError(ClipperError):
    """An API request failed (timeout, protocol error)."""


class CaptureError(ClipperError):
    """Content capture failed."""


class ScreenshotError(ClipperError):
    """Screenshot capture failed."""


class ScreenshotCancelled(ScreenshotError):  # noqa: N818 - a user action, not a failure
    """The user dismissed the screenshot selection."""


class OCRError(ClipperError):
    """OCR processing failed."""


class PathSecurityError(ClipperError):
    """A path failed security validation."""
