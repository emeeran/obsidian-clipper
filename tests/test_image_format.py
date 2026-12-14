"""Tests for optional-Pillow screenshot format conversion."""

from __future__ import annotations

import builtins
from pathlib import Path

import pytest

from obsidian_clipper.workflow.capture import _optimize_screenshot

Image = pytest.importorskip("PIL.Image")


@pytest.fixture
def png(tmp_path) -> Path:
    path = tmp_path / "shot.png"
    Image.new("RGBA", (20, 20), (255, 0, 0, 128)).save(path)
    return path


def test_png_is_untouched(png):
    before = png.stat().st_mtime_ns
    assert _optimize_screenshot(png, "png") == png
    assert png.stat().st_mtime_ns == before


@pytest.mark.parametrize("fmt,suffix", [("webp", ".webp"), ("jpeg", ".jpg")])
def test_converts_and_removes_png(png, fmt, suffix):
    out = _optimize_screenshot(png, fmt, quality=80)
    assert out.suffix == suffix and out.exists()
    assert not png.exists()
    with Image.open(out) as img:
        assert img.format == fmt.upper()


def test_without_pillow_keeps_png(png, monkeypatch, caplog):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "PIL":
            raise ImportError("no PIL")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert _optimize_screenshot(png, "webp") == png
    assert "needs Pillow" in caplog.text
