"""Tests for the offline queue, .env handling and the --setup wizard."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from obsidian_clipper.cli.setup import run_setup, write_env_file
from obsidian_clipper.config import Config, load_env_files, parse_verify, read_env_file
from obsidian_clipper.exceptions import APIConnectionError
from obsidian_clipper.workflow import CaptureSession
from obsidian_clipper.workflow.queue import (
    enqueue,
    flush_queue,
    pending_count,
    queue_dir,
)


@pytest.fixture(autouse=True)
def xdg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for var in list(os.environ):
        if var.startswith("OBSIDIAN_"):
            monkeypatch.delenv(var)
    return tmp_path


class TestQueue:
    def test_enqueue_create_with_image(self, tmp_path):
        shot = tmp_path / "shot.png"
        shot.write_bytes(b"png")
        session = CaptureSession(
            text="queued text", screenshot_path=shot, img_filename="shot.png"
        )
        entry_path = enqueue(session, "create", "Inbox/")

        entry = json.loads(entry_path.read_text())
        assert entry["mode"] == "create"
        assert entry["target"].startswith("Inbox/queued text_")
        assert "![[shot.png]]" in entry["content"]  # embed rendered for later upload
        assert (queue_dir() / f"{entry_path.stem}_shot.png").read_bytes() == b"png"
        assert stat.S_IMODE(entry_path.stat().st_mode) == 0o600
        assert pending_count() == 1

    def test_flush_delivers_in_order_and_cleans_up(self):
        enqueue(CaptureSession(text="one"), "create", "Inbox/")
        enqueue(CaptureSession(text="two"), "append", "Log.md")
        enqueue(CaptureSession(text="three"), "daily", "")
        client = MagicMock()
        assert flush_queue(client) == 3
        client.create_note.assert_called_once()
        client.append_to_note.assert_called_once_with(
            "Log.md", client.append_to_note.call_args[0][1]
        )
        client.append_periodic_note.assert_called_once()
        assert pending_count() == 0

    def test_flush_uploads_image(self, tmp_path):
        shot = tmp_path / "s.png"
        shot.write_bytes(b"png")
        enqueue(
            CaptureSession(ocr_text="x", screenshot_path=shot, img_filename="s.png"),
            "create",
            "",
        )
        client = MagicMock()
        assert flush_queue(client) == 1
        uploaded_path, name = client.upload_image.call_args[0]
        assert name == "s.png" and not Path(uploaded_path).exists()

    def test_flush_stops_when_offline(self):
        enqueue(CaptureSession(text="one"), "create", "")
        client = MagicMock()
        client.create_note.side_effect = APIConnectionError("down")
        assert flush_queue(client) == 0
        assert pending_count() == 1

    def test_failed_entry_kept(self):
        enqueue(CaptureSession(text="one"), "create", "")
        client = MagicMock()
        client.create_note.return_value = False
        assert flush_queue(client) == 0
        assert pending_count() == 1

    def test_no_queue_dir(self):
        assert flush_queue(MagicMock()) == 0


class TestEnvFiles:
    def test_parse(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text(
            "# comment\nOBSIDIAN_API_KEY=abc\nexport OBSIDIAN_TIMEOUT=5\n"
            'OBSIDIAN_DEFAULT_NOTE="My Notes/"\nOBSIDIAN_OCR_LANGUAGE=eng # inline\n'
            "garbage line\n"
        )
        assert read_env_file(env) == {
            "OBSIDIAN_API_KEY": "abc",
            "OBSIDIAN_TIMEOUT": "5",
            "OBSIDIAN_DEFAULT_NOTE": "My Notes/",
            "OBSIDIAN_OCR_LANGUAGE": "eng",
        }

    def test_missing_file(self, tmp_path):
        assert read_env_file(tmp_path / "nope") == {}

    def test_precedence_env_then_xdg_then_cwd(self, xdg, tmp_path, monkeypatch):
        (xdg / "config" / "obsidian-clipper").mkdir(parents=True)
        (xdg / "config" / "obsidian-clipper" / ".env").write_text(
            "OBSIDIAN_API_KEY=fromxdg\nOBSIDIAN_TIMEOUT=7\n"
        )
        cwd = tmp_path / "work"
        cwd.mkdir()
        (cwd / ".env").write_text("OBSIDIAN_TIMEOUT=99\nOBSIDIAN_OCR_LANGUAGE=deu\n")
        monkeypatch.chdir(cwd)
        monkeypatch.setenv("OBSIDIAN_API_KEY", "fromenv")

        load_env_files()
        assert os.environ["OBSIDIAN_API_KEY"] == "fromenv"
        assert os.environ["OBSIDIAN_TIMEOUT"] == "7"
        assert os.environ["OBSIDIAN_OCR_LANGUAGE"] == "deu"

    @pytest.mark.parametrize(
        "raw,expected",
        [(None, True), ("true", True), ("ON", True), ("false", False), ("0", False)],
    )
    def test_parse_verify_bool(self, raw, expected):
        assert parse_verify(raw) is expected

    def test_parse_verify_path(self):
        assert parse_verify("~/obs.crt") == str(Path("~/obs.crt").expanduser())

    def test_missing_cert_is_config_error(self, tmp_path):
        config = Config(
            api_key="a" * 32, verify_ssl=str(tmp_path / "nope.crt"), _loaded=True
        )
        assert any("certificate file not found" in e for e in config.validate())

    def test_vault_prefix_overrides(self, monkeypatch):
        monkeypatch.setenv("OBSIDIAN_API_KEY", "a" * 32)
        monkeypatch.setenv("OBSIDIAN_WORK_API_KEY", "b" * 32)
        monkeypatch.setenv("OBSIDIAN_WORK_VERIFY_SSL", "false")
        config = Config(_loaded=True)
        config.load(prefix="work")
        assert config.api_key == "b" * 32 and config.verify_ssl is False


class TestWriteEnvFile:
    def test_merges_and_preserves_other_keys(self, tmp_path):
        env = tmp_path / "c" / ".env"
        env.parent.mkdir()
        env.write_text("# keep me\nOBSIDIAN_API_KEY=old\nOBSIDIAN_OCR_LANGUAGE=deu\n")
        os.chmod(env, 0o644)
        write_env_file(
            env, {"OBSIDIAN_API_KEY": "new", "OBSIDIAN_BASE_URL": "https://x"}
        )
        assert env.read_text() == (
            "# keep me\nOBSIDIAN_API_KEY=new\nOBSIDIAN_OCR_LANGUAGE=deu\nOBSIDIAN_BASE_URL=https://x\n"
        )
        assert stat.S_IMODE(env.stat().st_mode) == 0o600

    def test_creates_file(self, tmp_path):
        env = tmp_path / "new" / ".env"
        write_env_file(env, {"A": "1"})
        assert env.read_text() == "A=1\n"


class TestRunSetup:
    def test_saves_after_successful_connection(self, tmp_path, capsys):
        env = tmp_path / ".env"
        answers = iter(
            ["", "Inbox/", "", "n"]
        )  # URL default, note, attachments, no cert
        with patch("obsidian_clipper.cli.setup.ObsidianClient") as client_class:
            client_class.return_value.__enter__.return_value.server_status.return_value = {
                "authenticated": True
            }
            code = run_setup(lambda _: next(answers), lambda _: "a" * 64, env)
        assert code == 0
        saved = read_env_file(env)
        assert saved["OBSIDIAN_API_KEY"] == "a" * 64
        assert saved["OBSIDIAN_BASE_URL"] == "https://127.0.0.1:27124"
        assert saved["OBSIDIAN_DEFAULT_NOTE"] == "Inbox/"
        assert "Connected" in capsys.readouterr().out

    def test_pins_certificate(self, tmp_path):
        env = tmp_path / ".env"
        answers = iter(["", "", "", "y"])
        cert = tmp_path / "obs.crt"
        with (
            patch("obsidian_clipper.cli.setup.fetch_certificate", return_value=cert),
            patch("obsidian_clipper.cli.setup.ObsidianClient"),
        ):
            assert run_setup(lambda _: next(answers), lambda _: "a" * 64, env) == 0
        assert read_env_file(env)["OBSIDIAN_VERIFY_SSL"] == str(cert)

    def test_keeps_existing_key_and_aborts_on_invalid(self, tmp_path):
        env = tmp_path / ".env"
        answers = iter(["ftp://bad", "", "", "N"])
        assert run_setup(lambda _: next(answers), lambda _: "", env) == 1
        assert not env.exists()
