"""Tests for the browser extension's native messaging host."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
import subprocess
import sys
from unittest.mock import patch

import pytest

from obsidian_clipper.capture import SourceType
from obsidian_clipper.cli import native_host
from obsidian_clipper.cli.main import main
from obsidian_clipper.cli.native_host import (
    EXTENSION_DIR,
    EXTENSION_ID,
    HOST_NAME,
    handle,
    host_manifest,
    install_extension,
    read_message,
    run_host,
    session_from_message,
    write_message,
)

ORIGIN = f"chrome-extension://{EXTENSION_ID}/"


def frame(obj) -> bytes:
    data = json.dumps(obj).encode()
    return struct.pack("=I", len(data)) + data


def unframe(raw: bytes) -> list[dict]:
    out, stream = [], io.BytesIO(raw)
    while (msg := read_message(stream)) is not None:
        out.append(msg)
    return out


class TestProtocol:
    def test_roundtrip(self):
        buf = io.BytesIO()
        write_message(buf, {"ok": True, "message": "héllo"})
        assert unframe(buf.getvalue()) == [{"ok": True, "message": "héllo"}]

    def test_eof(self):
        assert read_message(io.BytesIO(b"")) is None

    def test_oversized_rejected(self):
        with pytest.raises(ValueError, match="too large"):
            read_message(io.BytesIO(struct.pack("=I", 50 * 1024 * 1024)))

    def test_non_object_rejected(self):
        with pytest.raises(ValueError):
            read_message(io.BytesIO(frame([1, 2])))


class TestSessionFromMessage:
    def test_selection_with_citation(self):
        s = session_from_message(
            {
                "text": " Quote ",
                "title": "Article",
                "url": "https://www.nature.com/x",
                "browser": "Google Chrome",
            }
        )
        assert s.text == "Quote"
        assert s.citation.url == "https://www.nature.com/x"
        assert s.citation.source == "nature.com"
        assert s.citation.source_type is SourceType.BROWSER

    def test_no_selection_clips_link(self):
        s = session_from_message({"text": "", "title": "Page", "url": "https://a.org/"})
        assert s.text == "[Page](https://a.org/)"

    def test_title_and_url_cannot_break_out_of_lines(self):
        s = session_from_message(
            {
                "text": "x",
                "title": "Evil\n---\ntags: [x]",
                "url": "https://a.org/\nsource: y",
            }
        )
        md = s.to_markdown()
        assert "\ntags: [x]" not in md
        assert md.count("\nsource:") == 1

    def test_markdown_contains_url_everywhere(self):
        s = session_from_message({"text": "q", "title": "T", "url": "https://a.org/p"})
        md = s.to_markdown()
        assert 'source: "https://a.org/p"' in md
        assert "[T](<https://a.org/p>)" in md
        assert "from <https://a.org/p>." in md


class TestHandle:
    def test_ping(self):
        assert handle({"type": "ping"})["ok"] is True

    def test_unknown(self):
        assert handle({"type": "nope"})["ok"] is False

    @pytest.mark.parametrize(
        "daily,expected", [(False, "Obsidian"), (True, "daily note")]
    )
    def test_clip_runs_cli_save_path(self, daily, expected):
        with patch("obsidian_clipper.cli.main._run", return_value=0) as run:
            result = handle(
                {"type": "clip", "text": "t", "url": "https://a.org", "daily": daily}
            )
        assert result["ok"] is True and expected in result["message"]
        args, kwargs = run.call_args
        assert args[0].daily is daily
        assert kwargs["prepared"].text == "t"

    def test_clip_failure(self):
        with patch("obsidian_clipper.cli.main._run", return_value=1):
            assert handle({"type": "clip", "text": "t"})["ok"] is False


class TestRunHost:
    def test_serves_until_eof(self):
        out = io.BytesIO()
        assert (
            run_host(io.BytesIO(frame({"type": "ping"}) + frame({"type": "x"})), out)
            == 0
        )
        assert [m["ok"] for m in unframe(out.getvalue())] == [True, False]

    def test_bad_json(self):
        out = io.BytesIO()
        raw = struct.pack("=I", 3) + b"{x}"
        assert run_host(io.BytesIO(raw), out) == 1
        assert unframe(out.getvalue())[0]["ok"] is False

    def test_handler_crash_reported(self):
        out = io.BytesIO()
        with patch.object(native_host, "handle", side_effect=RuntimeError("boom")):
            run_host(io.BytesIO(frame({"type": "clip"})), out)
        assert unframe(out.getvalue()) == [
            {"ok": False, "message": "Internal error — see logs"}
        ]

    def test_stray_prints_do_not_corrupt_stdout(self):
        out = io.BytesIO()

        def noisy(msg):
            print("stray output")
            return {"ok": True}

        with patch.object(native_host, "handle", side_effect=noisy):
            run_host(io.BytesIO(frame({"type": "ping"})), out)
        assert unframe(out.getvalue()) == [{"ok": True}]

    def test_main_dispatches_on_chrome_origin(self):
        with patch("obsidian_clipper.cli.native_host.run_host", return_value=0) as run:
            assert main([ORIGIN]) == 0
        run.assert_called_once()


def test_extension_id_matches_manifest_key():
    manifest = json.loads((EXTENSION_DIR / "manifest.json").read_text())
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    assert "".join(chr(ord("a") + int(c, 16)) for c in digest) == EXTENSION_ID


def test_extension_files_present_and_consistent():
    manifest = json.loads((EXTENSION_DIR / "manifest.json").read_text())
    for icon in manifest["icons"].values():
        assert (EXTENSION_DIR / icon).is_file(), icon
    assert (EXTENSION_DIR / manifest["background"]["service_worker"]).is_file()
    assert f'"{HOST_NAME}"' in (EXTENSION_DIR / "background.js").read_text()
    assert "nativeMessaging" in manifest["permissions"]


class TestInstallExtension:
    def test_writes_manifest_for_present_browsers(self, tmp_path, capsys):
        (tmp_path / ".config" / "google-chrome").mkdir(parents=True)
        (tmp_path / ".config" / "BraveSoftware" / "Brave-Browser").mkdir(parents=True)
        with patch.object(
            native_host, "_host_executable", return_value="/usr/bin/obsidian-clipper"
        ):
            assert install_extension(home=tmp_path, launch=False) == 0
        for rel in ("google-chrome", "BraveSoftware/Brave-Browser"):
            path = (
                tmp_path
                / ".config"
                / rel
                / "NativeMessagingHosts"
                / f"{HOST_NAME}.json"
            )
            assert json.loads(path.read_text()) == host_manifest(
                "/usr/bin/obsidian-clipper"
            )
        assert not (tmp_path / ".config" / "chromium").exists()
        out = capsys.readouterr().out
        assert "Google Chrome, Brave" in out and str(EXTENSION_DIR) in out

    def test_requires_installed_command(self, tmp_path):
        with patch.object(native_host, "_host_executable", return_value=None):
            assert install_extension(home=tmp_path, launch=False) == 1

    def test_manifest_allows_only_our_extension(self):
        m = host_manifest("/x")
        assert m["allowed_origins"] == [ORIGIN] and m["type"] == "stdio"


def test_host_process_end_to_end(tmp_path):
    """Spawn the real entry point the way Chrome does and ping it."""
    proc = subprocess.run(
        [sys.executable, "-m", "obsidian_clipper", ORIGIN],
        input=frame({"type": "ping"}),
        capture_output=True,
        check=True,
        cwd=tmp_path,
    )
    [reply] = unframe(proc.stdout)
    assert reply["ok"] is True and reply["version"]
