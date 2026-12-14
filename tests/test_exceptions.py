"""Tests for the exception hierarchy."""

import pytest

from obsidian_clipper.exceptions import (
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


def test_message_only():
    err = ClipperError("boom")
    assert str(err) == "boom"
    assert err.message == "boom"
    assert err.context == {}


def test_context_rendered_and_none_dropped():
    err = APIConnectionError("down", url="https://127.0.0.1:27124", extra=None)
    assert err.context == {"url": "https://127.0.0.1:27124"}
    assert str(err) == "down (url='https://127.0.0.1:27124')"


@pytest.mark.parametrize(
    "cls",
    [
        ConfigurationError,
        APIConnectionError,
        APIRequestError,
        CaptureError,
        ScreenshotError,
        OCRError,
        PathSecurityError,
        ScreenshotCancelled,
    ],
)
def test_hierarchy(cls):
    assert issubclass(cls, ClipperError)
    with pytest.raises(ClipperError):
        raise cls("x")


def test_cancelled_is_screenshot_error():
    assert issubclass(ScreenshotCancelled, ScreenshotError)
