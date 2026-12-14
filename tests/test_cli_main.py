"""Orchestration tests for the CLI entry point (main / _run)."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from obsidian_clipper.capture import Citation, SourceType
from obsidian_clipper.cli.main import _validate_session, main
from obsidian_clipper.config import Config
from obsidian_clipper.exceptions import APIConnectionError, ScreenshotCancelled
from obsidian_clipper.workflow import CaptureSession

M = "obsidian_clipper.cli.main"
KEY = "a" * 32


@pytest.fixture
def mocks(tmp_path):
    """Patch main()'s collaborators; a real Config so validation is exercised."""
    config = Config(
        api_key=KEY, default_note="00-Inbox/Quick Captures.md", _loaded=True
    )
    shot = tmp_path / "shot.png"
    with (
        patch(f"{M}.get_config", return_value=config) as get_config,
        patch(f"{M}.ObsidianClient") as client_class,
        patch(f"{M}.prepare_capture_session") as prepare,
        patch(f"{M}.notify_success") as notify_success,
        patch(f"{M}.notify_error") as notify_error,
        patch(f"{M}.flush_queue", return_value=0) as flush,
        patch(f"{M}.enqueue") as enqueue,
    ):
        client = MagicMock()
        client.create_note.return_value = True
        client.append_to_note.return_value = True
        client.ensure_note_exists.return_value = True
        client.append_periodic_note.return_value = True
        client_class.return_value.__enter__.return_value = client
        prepare.return_value = CaptureSession(text="hello world")
        yield {
            "config": config,
            "get_config": get_config,
            "client_class": client_class,
            "client": client,
            "prepare": prepare,
            "notify_success": notify_success,
            "notify_error": notify_error,
            "flush": flush,
            "enqueue": enqueue,
            "shot": shot,
        }


def test_default_md_note_is_appended_to(mocks):
    """OBSIDIAN_DEFAULT_NOTE names a note, so captures go into it."""
    assert main([]) == 0
    mocks["client"].create_note.assert_not_called()
    assert (
        mocks["client"].append_to_note.call_args[0][0] == "00-Inbox/Quick Captures.md"
    )
    msg = mocks["notify_success"].call_args[0][1]
    assert msg.endswith("→ 00-Inbox/Quick Captures.md")
    mocks["client"].check_connection.assert_not_called()  # no preflight round trip


def test_new_note_flag_creates_note_in_folder(mocks):
    assert main(["--new-note"]) == 0
    note_path = mocks["client"].create_note.call_args[0][0]
    assert note_path.startswith("00-Inbox/hello world_")
    mocks["client"].append_to_note.assert_not_called()
    assert f"→ {note_path}" in mocks["notify_success"].call_args[0][1]


def test_new_note_for_root_md_target(mocks):
    assert main(["--new-note", "-n", "Inbox.md"]) == 0
    assert mocks["client"].create_note.call_args[0][0].startswith("hello world_")


def test_open_after_append(mocks):
    assert main(["--open"]) == 0
    assert mocks["client"].open_note.call_args[0][0] == "00-Inbox/Quick Captures.md"


def test_title_template_target_appends_per_source(mocks):
    from obsidian_clipper.capture import Citation

    mocks["prepare"].return_value = CaptureSession(
        text="hello world", citation=Citation(title="My Article: Part 1")
    )
    assert main(["-n", "00-Inbox/00-Transit/clipped/{title}.md"]) == 0
    path = "00-Inbox/00-Transit/clipped/My Article Part 1.md"
    mocks["client"].ensure_note_exists.assert_called_once_with(path)
    assert mocks["client"].append_to_note.call_args[0][0] == path
    assert mocks["notify_success"].call_args[0][1].endswith(f"→ {path}")


def test_folder_target_creates_note(mocks):
    assert main(["-n", "Clippings/"]) == 0
    assert (
        mocks["client"].create_note.call_args[0][0].startswith("Clippings/hello world_")
    )


def test_append_mode(mocks):
    assert main(["-a", "-n", "Notes/J.md"]) == 0
    mocks["client"].append_to_note.assert_called_once()
    assert mocks["client"].append_to_note.call_args[0][0] == "Notes/J.md"


def test_open_after_create(mocks):
    assert main(["--open", "--new-note"]) == 0
    opened = mocks["client"].open_note.call_args[0][0]
    assert opened == mocks["client"].create_note.call_args[0][0]


def test_daily(mocks):
    assert main(["--daily"]) == 0
    period, content = mocks["client"].append_periodic_note.call_args[0]
    assert period == "daily" and "hello world" in content


def test_daily_failure(mocks):
    mocks["client"].append_periodic_note.return_value = False
    assert main(["--daily"]) == 1
    mocks["notify_error"].assert_called_once()


def test_save_failure_notifies(mocks):
    mocks["client"].append_to_note.return_value = False
    assert main([]) == 1
    mocks["notify_error"].assert_called_once()


class TestOfflineQueue:
    def test_connection_error_queues_capture(self, mocks):
        mocks["client"].create_note.side_effect = APIConnectionError("refused")
        assert main(["-n", "Inbox/"]) == 0
        session, mode, target = mocks["enqueue"].call_args[0]
        assert (mode, target) == ("create", "Inbox/")
        assert "queued" in mocks["notify_success"].call_args[0][1]

    @pytest.mark.parametrize(
        "argv,mode", [(["--daily"], "daily"), (["-a", "-n", "N.md"], "append")]
    )
    def test_queue_mode(self, mocks, argv, mode):
        mocks["client"].append_periodic_note.side_effect = APIConnectionError("x")
        mocks["client"].ensure_note_exists.side_effect = APIConnectionError("x")
        assert main(argv) == 0
        assert mocks["enqueue"].call_args[0][1] == mode

    def test_queue_write_failure(self, mocks):
        mocks["client"].create_note.side_effect = APIConnectionError("x")
        mocks["enqueue"].side_effect = OSError("disk full")
        assert main(["--new-note"]) == 1
        mocks["notify_error"].assert_called_once()

    def test_success_flushes_queue(self, mocks):
        mocks["flush"].return_value = 2
        assert main([]) == 0
        mocks["flush"].assert_called_once_with(mocks["client"])
        assert "Delivered 2" in mocks["notify_success"].call_args[0][1]


class TestTempCleanup:
    def _with_shot(self, mocks):
        mocks["shot"].write_bytes(b"png")
        mocks["prepare"].return_value = CaptureSession(
            ocr_text="ocr", screenshot_path=mocks["shot"], img_filename="shot.png"
        )

    def test_cleaned_after_success(self, mocks):
        self._with_shot(mocks)
        assert main(["-s"]) == 0
        assert not mocks["shot"].exists()

    def test_cleaned_after_dry_run(self, mocks, capsys):
        self._with_shot(mocks)
        assert main(["-s", "--dry-run"]) == 0
        assert not mocks["shot"].exists()

    def test_cleaned_after_queueing(self, mocks):
        self._with_shot(mocks)
        mocks["client"].upload_image.side_effect = APIConnectionError("x")
        assert main(["-s"]) == 0
        mocks["enqueue"].assert_called_once()
        assert not mocks["shot"].exists()

    def test_upload_failure_mentioned(self, mocks):
        self._with_shot(mocks)
        mocks["client"].upload_image.return_value = False
        assert main(["-s"]) == 0
        assert "upload failed" in mocks["notify_success"].call_args[0][1]


class TestDryRun:
    def test_prints_markdown_without_api_key(self, mocks, capsys):
        mocks["config"].api_key = ""
        assert main(["--dry-run"]) == 0
        assert "hello world" in capsys.readouterr().out
        mocks["client_class"].assert_not_called()

    def test_error_when_nothing_selected(self, mocks, capsys):
        mocks["prepare"].return_value = CaptureSession()
        assert main(["--dry-run"]) == 1
        assert "No text selected" in capsys.readouterr().err


class TestConfigAndVault:
    def test_invalid_config(self, mocks):
        mocks["config"].api_key = ""
        assert main([]) == 1
        assert mocks["notify_error"].call_args[0][0] == "Configuration Error"

    def test_vault_config_used_instead_of_global(self, mocks):
        mocks["config"].api_key = ""  # global config invalid
        vault = Config(api_key="b" * 32, default_note="Work/", _loaded=True)
        with patch(f"{M}.get_vault_config", return_value=vault) as gvc:
            assert main(["--vault", "work"]) == 0
        gvc.assert_called_once_with("work")
        assert mocks["client_class"].call_args[0][0] is vault
        assert mocks["prepare"].call_args[0][1] is vault

    def test_invalid_vault(self, mocks):
        with patch(
            f"{M}.get_vault_config", return_value=Config(api_key="", _loaded=True)
        ):
            assert main(["--vault", "work"]) == 1
        assert "Vault 'work'" in mocks["notify_error"].call_args[0][1]


class TestProfiles:
    def test_research_profile(self, mocks):
        assert main(["-p", "research"]) == 0
        assert (
            mocks["client"].append_to_note.call_args[0][0]
            == "00-Inbox/Research Note.md"
        )
        args = mocks["prepare"].call_args[0][0]
        assert args.tags == "research,reading" and args.no_ocr is False

    def test_profile_without_ocr_sets_no_ocr(self, mocks):
        assert main(["-p", "quick"]) == 0
        assert mocks["prepare"].call_args[0][0].no_ocr is True

    def test_explicit_args_win(self, mocks):
        assert main(["-p", "research", "-t", "mine", "-n", "X.md"]) == 0
        args = mocks["prepare"].call_args[0][0]
        assert args.tags == "mine" and args.note == "X.md"

    def test_unknown_profile(self, mocks, capsys):
        assert main(["-p", "nope"]) == 1
        assert "Unknown profile" in capsys.readouterr().err


class TestPicker:
    def test_picked_note_used_for_append(self, mocks):
        mocks["client"].list_notes.return_value = ["A.md", "B.md"]
        with patch(
            f"{M}.run_command_safely",
            return_value=MagicMock(returncode=0, stdout="B.md\n"),
        ) as run:
            assert main(["--pick", "-a"]) == 0
        assert run.call_args.kwargs["input_text"] == "A.md\nB.md"
        assert mocks["client"].append_to_note.call_args[0][0] == "B.md"

    def test_cancel_does_not_launch_second_picker(self, mocks):
        mocks["client"].list_notes.return_value = ["A.md"]
        with patch(
            f"{M}.run_command_safely", return_value=MagicMock(returncode=130, stdout="")
        ) as run:
            assert main(["--pick"]) == 1
        assert run.call_count == 1

    def test_falls_back_to_rofi(self, mocks):
        mocks["client"].list_notes.return_value = ["A.md"]
        effects = [FileNotFoundError(), MagicMock(returncode=0, stdout="A.md")]
        with patch(f"{M}.run_command_safely", side_effect=effects):
            assert main(["--pick", "-a"]) == 0

    def test_empty_vault(self, mocks):
        mocks["client"].list_notes.return_value = []
        assert main(["--pick"]) == 1


class TestErrors:
    def test_screenshot_cancel_is_silent(self, mocks):
        mocks["prepare"].side_effect = ScreenshotCancelled("cancelled")
        assert main(["-s"]) == 1
        mocks["notify_error"].assert_not_called()

    def test_unexpected_error(self, mocks):
        mocks["prepare"].side_effect = RuntimeError("boom")
        assert main([]) == 1
        assert mocks["notify_error"].call_args[0][0] == "Unexpected Error"

    def test_keyboard_interrupt(self, mocks):
        mocks["prepare"].side_effect = KeyboardInterrupt
        assert main([]) == 130


def test_setup_dispatch():
    with patch("obsidian_clipper.cli.setup.run_setup", return_value=0) as run:
        assert main(["--setup"]) == 0
        assert main(["--config-ui"]) == 0  # legacy alias
    assert run.call_count == 2


class TestValidateSession:
    def _args(self, screenshot=False):
        return MagicMock(screenshot=screenshot)

    def test_pdf_without_page(self):
        s = CaptureSession(
            text="x", citation=Citation(title="a.pdf", source_type=SourceType.PDF)
        )
        assert "Page number" in _validate_session(s, self._args())

    def test_image_only_screenshot_ok(self, tmp_path):
        s = CaptureSession(screenshot_path=tmp_path / "a.png")
        assert _validate_session(s, self._args(screenshot=True)) is None

    def test_screenshot_without_image(self):
        assert "no image" in _validate_session(
            CaptureSession(), self._args(screenshot=True)
        )

    def test_no_display_hint(self):
        with patch(f"{M}.detect_display_server", return_value="unknown"):
            assert "No display server" in _validate_session(
                CaptureSession(), self._args()
            )
        with patch(f"{M}.detect_display_server", return_value="x11"):
            assert "No display server" not in _validate_session(
                CaptureSession(), self._args()
            )


def test_module_runs_as_script():
    result = subprocess.run(
        ["python", "-m", "obsidian_clipper", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.startswith("obsidian-clipper ")
