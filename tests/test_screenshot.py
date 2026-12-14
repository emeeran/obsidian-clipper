"""Tests for screenshot capture and OCR."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from obsidian_clipper.capture.screenshot import (
    ScreenshotCapture,
    _capture_with_flameshot,
    _capture_with_flameshot_raw,
    _capture_with_gnome_screenshot,
    _capture_with_grim,
    _capture_with_scrot,
    _capture_with_spectacle,
    _preprocess_for_ocr,
    _save_clipboard_image,
    _tsv_to_text_conf,
    _wait_for_file,
    create_temp_screenshot,
    ocr_image,
    take_screenshot,
)
from obsidian_clipper.exceptions import OCRError, ScreenshotCancelled, ScreenshotError

MOD = "obsidian_clipper.capture.screenshot"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
TSV_HEADER = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext"


def _tsv(word_rows):
    """Build tesseract TSV output from (block, par, line, conf, text) rows."""
    rows = [TSV_HEADER]
    for i, (block, par, line, conf, text) in enumerate(word_rows):
        rows.append(
            f"5\t1\t{block}\t{par}\t{line}\t{i + 1}\t10\t10\t50\t12\t{conf}\t{text}"
        )
    return "\n".join(rows)


def proc(returncode=0, stdout=b"", stderr=b""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class TestWaitForFile:
    """Tests for _wait_for_file function."""

    def test_wait_for_file_exists_immediately(self, tmp_path):
        """Test returns True when file exists immediately."""
        test_file = tmp_path / "test.png"
        test_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

        result = _wait_for_file(test_file, timeout=1.0)

        assert result is True

    def test_wait_for_file_not_exists(self, tmp_path):
        """Test returns False when file doesn't exist."""
        test_file = tmp_path / "nonexistent.png"

        result = _wait_for_file(test_file, timeout=0.1)

        assert result is False

    def test_wait_for_file_empty_file(self, tmp_path):
        """Test returns False for empty file."""
        test_file = tmp_path / "empty.png"
        test_file.write_bytes(b"")

        result = _wait_for_file(test_file, timeout=0.1)

        assert result is False

    def test_wait_for_file_appears_later(self, tmp_path):
        """Test waits for file to appear."""
        import threading
        import time

        test_file = tmp_path / "delayed.png"

        def create_file_later():
            time.sleep(0.1)
            test_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

        thread = threading.Thread(target=create_file_later)
        thread.start()

        result = _wait_for_file(test_file, timeout=1.0)
        thread.join()

        assert result is True

    def test_wait_for_file_with_string_path(self, tmp_path):
        """Test works with string path."""
        test_file = tmp_path / "test.png"
        test_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

        result = _wait_for_file(str(test_file), timeout=1.0)

        assert result is True


class TestTakeScreenshot:
    @pytest.fixture(autouse=True)
    def tools(self):
        with (
            patch(f"{MOD}._capture_with_flameshot") as fs,
            patch(f"{MOD}._capture_with_grim") as grim,
            patch(f"{MOD}._capture_with_scrot") as scrot,
        ):
            yield fs, grim, scrot

    def test_x11_order_flameshot_grim_scrot(self, tools, monkeypatch):
        monkeypatch.setattr(f"{MOD}.detect_display_server", lambda: "x11")
        fs, grim, scrot = tools
        fs.return_value = grim.return_value = False
        scrot.return_value = True
        assert take_screenshot("/x.png") is True
        fs.assert_called_once()
        grim.assert_called_once()
        scrot.assert_called_once()

    def test_wayland_tries_grim_first(self, tools, monkeypatch):
        monkeypatch.setattr(f"{MOD}.detect_display_server", lambda: "wayland")
        monkeypatch.setattr(f"{MOD}.detect_compositor", lambda: "sway")
        fs, grim, scrot = tools
        grim.return_value = True
        assert take_screenshot("/x.png") is True
        fs.assert_not_called()

    def test_cancel_stops_auto_fallback(self, tools, monkeypatch):
        """Esc in the first tool must not pop up another selection UI."""
        monkeypatch.setattr(f"{MOD}.detect_display_server", lambda: "x11")
        fs, grim, scrot = tools
        fs.side_effect = ScreenshotCancelled("cancelled")
        with pytest.raises(ScreenshotCancelled):
            take_screenshot("/x.png")
        grim.assert_not_called()
        scrot.assert_not_called()

    def test_auto_no_tool_raises(self, tools, monkeypatch):
        monkeypatch.setattr(f"{MOD}.detect_display_server", lambda: "x11")
        for t in tools:
            t.return_value = False
        with pytest.raises(ScreenshotError, match="No compatible screenshot tool"):
            take_screenshot("/x.png")

    @pytest.mark.parametrize(
        "name,index", [("flameshot", 0), ("grim", 1), ("scrot", 2)]
    )
    def test_explicit_tool(self, tools, name, index):
        tools[index].return_value = True
        assert take_screenshot("/x.png", tool=name) is True
        tools[index].assert_called_once()

    @pytest.mark.parametrize(
        "name,index", [("flameshot", 0), ("grim", 1), ("scrot", 2)]
    )
    def test_explicit_tool_failure(self, tools, name, index):
        tools[index].return_value = False
        with pytest.raises(ScreenshotError, match=f"{name} capture failed"):
            take_screenshot("/x.png", tool=name)

    def test_unknown_tool(self):
        with pytest.raises(ScreenshotError, match="Unknown screenshot tool"):
            take_screenshot("/x.png", tool="paint")

    def test_annotate_passed_to_flameshot(self, tools):
        tools[0].return_value = True
        take_screenshot("/x.png", tool="flameshot", annotate=True)
        assert tools[0].call_args.kwargs["annotate"] is True


class TestFlameshotRaw:
    def test_writes_png(self, tmp_path):
        out = tmp_path / "s.png"
        with patch(f"{MOD}.run_command_safely", return_value=proc(stdout=PNG)):
            assert _capture_with_flameshot_raw(str(out)) is True
        assert out.read_bytes() == PNG

    def test_non_png_output(self, tmp_path):
        with patch(f"{MOD}.run_command_safely", return_value=proc(stdout=b"nope")):
            assert _capture_with_flameshot_raw(str(tmp_path / "s.png")) is False

    def test_abort_raises_cancelled(self, tmp_path):
        result = proc(1, b"", b"flameshot: info: Screenshot aborted.")
        with (
            patch(f"{MOD}.run_command_safely", return_value=result),
            pytest.raises(ScreenshotCancelled),
        ):
            _capture_with_flameshot_raw(str(tmp_path / "s.png"))

    @pytest.mark.parametrize(
        "exc", [FileNotFoundError(), subprocess.TimeoutExpired("f", 60)]
    )
    def test_missing_or_timeout(self, tmp_path, exc):
        with patch(f"{MOD}.run_command_safely", side_effect=exc):
            assert _capture_with_flameshot_raw(str(tmp_path / "s.png")) is False


class TestFlameshot:
    def test_raw_success_skips_gui(self):
        with (
            patch(f"{MOD}._capture_with_flameshot_raw", return_value=True),
            patch(f"{MOD}.run_command_safely") as run,
        ):
            assert _capture_with_flameshot("/x.png") is True
        run.assert_not_called()

    def test_gui_fallback_writes_file(self, tmp_path):
        out = tmp_path / "s.png"

        def gui(cmd, **kw):
            out.write_bytes(PNG)
            return proc(stdout="", stderr="")

        with (
            patch(f"{MOD}._capture_with_flameshot_raw", return_value=False),
            patch(f"{MOD}.run_command_safely", side_effect=gui) as run,
        ):
            assert _capture_with_flameshot(str(out)) is True
        assert run.call_args[0][0] == ["flameshot", "gui", "-p", str(out)]

    def test_annotate_skips_raw_and_auto_accept(self, tmp_path):
        out = tmp_path / "s.png"
        out.write_bytes(PNG)
        with (
            patch(f"{MOD}._capture_with_flameshot_raw") as raw,
            patch(
                f"{MOD}.run_command_safely", return_value=proc(stdout="", stderr="")
            ) as run,
        ):
            assert _capture_with_flameshot(str(out), annotate=True) is True
        raw.assert_not_called()
        assert "--accept-on-select" not in run.call_args[0][0]

    def test_gui_cancel(self, tmp_path):
        with (
            patch(f"{MOD}._capture_with_flameshot_raw", return_value=False),
            patch(
                f"{MOD}.run_command_safely",
                return_value=proc(1, "", "Screenshot aborted."),
            ),
            pytest.raises(ScreenshotCancelled),
        ):
            _capture_with_flameshot(str(tmp_path / "s.png"))

    def test_clipboard_fallback(self, tmp_path):
        with (
            patch(f"{MOD}._capture_with_flameshot_raw", return_value=False),
            patch(f"{MOD}.run_command_safely", return_value=proc(stdout="", stderr="")),
            patch(f"{MOD}._wait_for_file", return_value=False),
            patch(f"{MOD}._save_clipboard_image", return_value=True) as clip,
        ):
            assert _capture_with_flameshot(str(tmp_path / "s.png")) is True
        clip.assert_called_once()

    def test_not_installed(self, tmp_path):
        with (
            patch(f"{MOD}._capture_with_flameshot_raw", return_value=False),
            patch(f"{MOD}.run_command_safely", side_effect=FileNotFoundError()),
        ):
            assert _capture_with_flameshot(str(tmp_path / "s.png")) is False


class TestClipboardImage:
    def test_saves_png(self, tmp_path):
        out = tmp_path / "c.png"
        with patch(f"{MOD}.run_command_safely", return_value=proc(stdout=PNG)):
            assert _save_clipboard_image(str(out)) is True
        assert out.read_bytes() == PNG

    @pytest.mark.parametrize(
        "result", [proc(1), proc(stdout=b""), proc(stdout=b"text")]
    )
    def test_no_image(self, tmp_path, result):
        out = tmp_path / "c.png"
        with patch(f"{MOD}.run_command_safely", return_value=result):
            assert _save_clipboard_image(str(out)) is False
        assert not out.exists()


class TestDesktopOrder:
    @pytest.mark.parametrize(
        "compositor,first,second",
        [
            ("gnome", "_capture_with_gnome_screenshot", "_capture_with_flameshot"),
            ("kde", "_capture_with_spectacle", "_capture_with_flameshot"),
        ],
    )
    def test_wayland_desktop_order(self, monkeypatch, compositor, first, second):
        monkeypatch.setattr(f"{MOD}.detect_display_server", lambda: "wayland")
        monkeypatch.setattr(f"{MOD}.detect_compositor", lambda: compositor)
        with (
            patch(f"{MOD}.{first}", return_value=False) as a,
            patch(f"{MOD}.{second}", return_value=True) as b,
            patch(f"{MOD}._capture_with_grim") as grim,
        ):
            assert take_screenshot("/x.png") is True
        a.assert_called_once()
        b.assert_called_once()
        grim.assert_not_called()  # needs wlr-screencopy, absent on Mutter/KWin

    @pytest.mark.parametrize(
        "name,func",
        [("gnome-screenshot", "gnome_screenshot"), ("spectacle", "spectacle")],
    )
    def test_explicit(self, name, func):
        with patch(f"{MOD}._capture_with_{func}", return_value=True) as f:
            assert take_screenshot("/x.png", tool=name) is True
        f.assert_called_once()


class TestDesktopTools:
    @pytest.mark.parametrize(
        "func,argv0",
        [
            (_capture_with_gnome_screenshot, "gnome-screenshot"),
            (_capture_with_spectacle, "spectacle"),
        ],
    )
    def test_success(self, tmp_path, func, argv0):
        out = tmp_path / "d.png"

        def run(cmd, **kw):
            out.write_bytes(PNG)
            return proc(0, "", "")

        with patch(f"{MOD}.run_command_safely", side_effect=run) as mock:
            assert func(str(out)) is True
        cmd = mock.call_args[0][0]
        assert cmd[0] == argv0 and str(out) in cmd

    @pytest.mark.parametrize(
        "func", [_capture_with_gnome_screenshot, _capture_with_spectacle]
    )
    def test_clean_exit_without_file_is_cancel(self, tmp_path, func):
        with (
            patch(f"{MOD}.run_command_safely", return_value=proc(0, "", "")),
            patch(f"{MOD}._wait_for_file", return_value=False),
            pytest.raises(ScreenshotCancelled),
        ):
            func(str(tmp_path / "d.png"))

    @pytest.mark.parametrize(
        "func", [_capture_with_gnome_screenshot, _capture_with_spectacle]
    )
    def test_error_exit_is_failure(self, tmp_path, func):
        with patch(f"{MOD}.run_command_safely", return_value=proc(1, "", "boom")):
            assert func(str(tmp_path / "d.png")) is False

    @pytest.mark.parametrize(
        "func", [_capture_with_gnome_screenshot, _capture_with_spectacle]
    )
    def test_not_installed(self, tmp_path, func):
        with patch(f"{MOD}.run_command_safely", side_effect=FileNotFoundError()):
            assert func(str(tmp_path / "d.png")) is False


class TestGrim:
    def test_success(self, tmp_path):
        out = tmp_path / "g.png"

        def run(cmd, **kw):
            if cmd[0] == "slurp":
                return proc(stdout="10,10 100x100\n", stderr="")
            out.write_bytes(PNG)
            return proc(stdout="", stderr="")

        with patch(f"{MOD}.run_command_safely", side_effect=run) as mock:
            assert _capture_with_grim(str(out)) is True
        assert mock.call_args[0][0] == ["grim", "-g", "10,10 100x100", str(out)]

    def test_slurp_cancel(self, tmp_path):
        with (
            patch(
                f"{MOD}.run_command_safely",
                return_value=proc(1, "", "selection cancelled\n"),
            ),
            pytest.raises(ScreenshotCancelled),
        ):
            _capture_with_grim(str(tmp_path / "g.png"))

    def test_slurp_other_failure_is_not_cancel(self, tmp_path):
        result = proc(1, "", "failed to connect to display")
        with patch(f"{MOD}.run_command_safely", return_value=result):
            assert _capture_with_grim(str(tmp_path / "g.png")) is False

    def test_not_installed(self, tmp_path):
        with patch(f"{MOD}.run_command_safely", side_effect=FileNotFoundError()):
            assert _capture_with_grim(str(tmp_path / "g.png")) is False


class TestScrot:
    def test_success_overwrites(self, tmp_path):
        out = tmp_path / "s.png"

        def run(cmd, **kw):
            out.write_bytes(PNG)
            return proc(stdout="", stderr="")

        with patch(f"{MOD}.run_command_safely", side_effect=run) as mock:
            assert _capture_with_scrot(str(out)) is True
        assert mock.call_args[0][0] == ["scrot", "-s", "-o", str(out)]

    def test_cancel(self, tmp_path):
        result = proc(1, "", "scrot: Key was pressed, aborting selection")
        with (
            patch(f"{MOD}.run_command_safely", return_value=result),
            pytest.raises(ScreenshotCancelled),
        ):
            _capture_with_scrot(str(tmp_path / "s.png"))

    def test_not_installed(self, tmp_path):
        with patch(f"{MOD}.run_command_safely", side_effect=FileNotFoundError()):
            assert _capture_with_scrot(str(tmp_path / "s.png")) is False


class TestPreprocessForOcr:
    """Tests for _preprocess_for_ocr."""

    def test_dark_image_is_inverted(self, tmp_path):
        """Dark-mode screenshots get inverted to dark-text-on-light for OCR."""
        from PIL import Image, ImageStat

        img_file = tmp_path / "dark.png"
        Image.new("L", (50, 50), 20).save(img_file)

        out = _preprocess_for_ocr(img_file)

        with Image.open(out) as processed:
            assert ImageStat.Stat(processed).mean[0] > 128
        out.unlink(missing_ok=True)

    def test_light_image_stays_light(self, tmp_path):
        """Already-light images are not inverted."""
        from PIL import Image, ImageStat

        img_file = tmp_path / "light.png"
        Image.new("L", (50, 50), 240).save(img_file)

        out = _preprocess_for_ocr(img_file)

        with Image.open(out) as processed:
            assert ImageStat.Stat(processed).mean[0] > 128
        out.unlink(missing_ok=True)


class TestTsvToTextConf:
    """Tests for _tsv_to_text_conf parsing."""

    def test_groups_words_by_line_with_block_gaps(self):
        tsv = _tsv(
            [
                (1, 1, 1, 95.0, "Hello"),
                (1, 1, 1, 95.0, "world"),
                (2, 1, 1, 90.0, "Second"),
            ]
        )
        text, conf = _tsv_to_text_conf(tsv)
        assert text == "Hello world\n\nSecond"
        assert conf == pytest.approx((95.0 + 95.0 + 90.0) / 3)

    def test_drops_header_rows_and_negative_confidence(self):
        tsv = _tsv([(1, 1, 1, -1.0, "junk"), (1, 1, 1, 80.0, "kept")])
        text, conf = _tsv_to_text_conf(tsv)
        assert text == "kept"
        assert conf == 80.0

    def test_empty_or_garbage_returns_zero_conf(self):
        assert _tsv_to_text_conf("") == ("", 0.0)
        assert _tsv_to_text_conf("garbage\trow") == ("", 0.0)


class TestOcrImage:
    @pytest.fixture
    def img(self, tmp_path):
        f = tmp_path / "test.png"
        f.write_bytes(PNG)
        return f

    @pytest.fixture(autouse=True)
    def no_preprocess(self):
        with patch(f"{MOD}._preprocess_for_ocr", side_effect=lambda p: p):
            yield

    def test_success_uses_config_language(self, img):
        cfg = MagicMock(ocr_language="eng", ocr_psm=None)
        with (
            patch(f"{MOD}.get_config", return_value=cfg),
            patch(
                f"{MOD}.run_command_safely",
                return_value=MagicMock(stdout=_tsv([(1, 1, 1, 95.0, "Hi")])),
            ) as run,
        ):
            assert ocr_image(img) == "Hi"
        assert all(c[0][0][4] == "eng" for c in run.call_args_list)

    def test_explicit_language_and_psm_skip_config(self, img):
        with (
            patch(f"{MOD}.get_config") as get_config,
            patch(
                f"{MOD}.run_command_safely",
                return_value=MagicMock(stdout=_tsv([(1, 1, 1, 90.0, "Texte")])),
            ) as run,
        ):
            assert ocr_image(img, language="fra", psm=6) == "Texte"
        get_config.assert_not_called()
        assert run.call_count == 1
        assert run.call_args[0][0] == [
            "tesseract",
            str(img),
            "stdout",
            "-l",
            "fra",
            "--psm",
            "6",
            "tsv",
        ]

    def test_picks_higher_confidence_psm(self, img):
        outputs = {
            "3": _tsv([(1, 1, 1, 40.0, "marginal layout pass")]),
            "6": _tsv([(1, 1, 1, 92.0, "clean"), (1, 1, 1, 94.0, "block pass")]),
        }

        def run(cmd, **kw):
            return MagicMock(stdout=outputs[cmd[cmd.index("--psm") + 1]])

        with patch(f"{MOD}.run_command_safely", side_effect=run) as mock:
            assert ocr_image(img, language="eng") == "clean block pass"
        assert sorted(c[0][0][-2] for c in mock.call_args_list) == ["3", "6"]

    def test_missing_file_returns_empty(self, tmp_path):
        assert ocr_image(tmp_path / "nope.png", language="eng", psm=3) == ""

    def test_tesseract_missing(self, img):
        with (
            patch(f"{MOD}.run_command_safely", side_effect=FileNotFoundError()),
            pytest.raises(OCRError, match="Tesseract not found"),
        ):
            ocr_image(img, language="eng", psm=3)

    def test_failure_wrapped(self, img):
        with (
            patch(f"{MOD}.run_command_safely", side_effect=RuntimeError("boom")),
            pytest.raises(OCRError, match="OCR processing failed"),
        ):
            ocr_image(img, language="eng", psm=3)

    def test_preprocessed_file_removed(self, img):
        pre = img.with_suffix(".ocr.png")
        pre.write_bytes(PNG)
        with (
            patch(f"{MOD}._preprocess_for_ocr", return_value=pre),
            patch(f"{MOD}.run_command_safely", return_value=MagicMock(stdout=_tsv([]))),
        ):
            ocr_image(img, language="eng", psm=3)
        assert not pre.exists()


class TestCreateTempScreenshot:
    def test_uses_runtime_dir_with_random_name(self, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        a, b = create_temp_screenshot(), create_temp_screenshot()
        assert a.parent == tmp_path and a.suffix == ".png"
        assert a != b
        assert not a.exists()

    def test_private_dir_without_runtime_dir(self, monkeypatch):
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        path = create_temp_screenshot()
        assert (path.parent.stat().st_mode & 0o777) == 0o700
        path.parent.rmdir()


class TestScreenshotCapture:
    @pytest.fixture(autouse=True)
    def runtime(self, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    def _fake_shot(self, path, tool, annotate=False):
        Path(path).write_bytes(PNG)
        return True

    def test_capture_with_ocr(self):
        with (
            patch(f"{MOD}.take_screenshot", side_effect=self._fake_shot),
            patch(f"{MOD}.ocr_image", return_value="ocr text") as ocr,
        ):
            cap = ScreenshotCapture(ocr_language="deu", ocr_psm=6)
            path, text = cap.capture()
        assert path is not None and path.exists() and text == "ocr text"
        ocr.assert_called_once_with(path, "deu", 6)
        cap.cleanup()
        assert not path.exists()

    def test_capture_without_ocr(self):
        with (
            patch(f"{MOD}.take_screenshot", side_effect=self._fake_shot),
            patch(f"{MOD}.ocr_image") as ocr,
        ):
            path, text = ScreenshotCapture(perform_ocr=False).capture()
        assert text == ""
        ocr.assert_not_called()

    def test_ocr_error_keeps_screenshot(self):
        with (
            patch(f"{MOD}.take_screenshot", side_effect=self._fake_shot),
            patch(f"{MOD}.ocr_image", side_effect=OCRError("x")),
        ):
            path, text = ScreenshotCapture().capture()
        assert path is not None and text == ""

    def test_failure_returns_none(self):
        with patch(f"{MOD}.take_screenshot", side_effect=ScreenshotError("no tool")):
            assert ScreenshotCapture().capture() == (None, "")

    def test_cancel_propagates_and_cleans_up(self, tmp_path):
        def cancel(path, tool, annotate=False):
            Path(path).write_bytes(b"partial")
            raise ScreenshotCancelled("cancelled")

        with (
            patch(f"{MOD}.take_screenshot", side_effect=cancel),
            pytest.raises(ScreenshotCancelled),
        ):
            ScreenshotCapture().capture()
        assert list(tmp_path.glob("*.png")) == []

    def test_context_manager_cleans_up(self):
        with (
            patch(f"{MOD}.take_screenshot", side_effect=self._fake_shot),
            patch(f"{MOD}.ocr_image", return_value=""),
            ScreenshotCapture() as cap,
        ):
            path, _ = cap.capture()
            assert path.exists()
        assert not path.exists()
