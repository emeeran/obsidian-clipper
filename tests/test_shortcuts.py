"""Tests for global-shortcut registration (fake gsettings, no real desktop)."""

from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from obsidian_clipper.cli import shortcuts as sc
from obsidian_clipper.utils.command import CommandError

RUN = "obsidian_clipper.cli.shortcuts.run_command_safely"
EXE = "/usr/bin/obsidian-clipper"
TEXT, SHOT = (s.gnome_path for s in sc.SHORTCUTS)


class FakeGsettings:
    """In-memory gsettings: values are stored as gsettings prints them."""

    def __init__(self, custom: dict[str, dict[str, str]] | None = None, builtin=""):
        self.values: dict[tuple[str, str], str] = {}
        custom = custom or {}
        paths = list(custom)
        self.values[(sc.MEDIA_KEYS, "custom-keybindings")] = (
            repr(paths) if paths else "@as []"
        )
        for path, keys in custom.items():
            for key, value in keys.items():
                self.values[(f"{sc.CUSTOM}:{path}", key)] = repr(value)
        self.builtin = builtin

    def __call__(self, cmd, **kw):
        assert cmd[0] == "gsettings"
        op, schema, *rest = cmd[1:]
        out = ""
        if op == "list-recursively":
            out = self.builtin if schema == "org.gnome.desktop.wm.keybindings" else ""
        elif op == "get":
            out = self.values.get((schema, rest[0]), "''")
        elif op == "set":
            value = rest[1]
            self.values[(schema, rest[0])] = (
                value if rest[0] == "custom-keybindings" else repr(value)
            )
        elif op == "reset":
            self.values.pop((schema, rest[0]), None)
        return subprocess.CompletedProcess(cmd, 0, out + "\n", "")

    def get(self, schema, key):
        return self.values.get((schema, key))


@pytest.fixture
def gnome(monkeypatch):
    for var in ("HYPRLAND_INSTANCE_SIGNATURE", "SWAYSOCK", "KDE_FULL_SESSION"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    monkeypatch.setattr(sc.shutil, "which", lambda name: EXE)


@pytest.mark.usefixtures("gnome")
class TestGnome:
    def test_install_registers_and_lists_paths(self, capsys):
        fake = FakeGsettings({"/x/custom0/": {"name": "CopyQ", "binding": "<Super>q"}})
        with patch(RUN, side_effect=fake):
            assert sc.install_shortcuts() == 0
        paths = fake.get(sc.MEDIA_KEYS, "custom-keybindings")
        assert paths == repr(["/x/custom0/", TEXT, SHOT])  # existing entry kept
        assert fake.get(f"{sc.CUSTOM}:{TEXT}", "command") == repr(EXE)
        assert fake.get(f"{sc.CUSTOM}:{SHOT}", "command") == repr(f"{EXE} -s")
        assert fake.get(f"{sc.CUSTOM}:{SHOT}", "binding") == repr("<Primary><Alt>s")
        assert "Ctrl+Alt+C" in capsys.readouterr().out

    def test_install_from_empty_list(self):
        fake = FakeGsettings()
        with patch(RUN, side_effect=fake):
            assert sc.install_shortcuts() == 0
        assert fake.get(sc.MEDIA_KEYS, "custom-keybindings") == repr([TEXT, SHOT])

    def test_reinstall_is_idempotent(self):
        fake = FakeGsettings()
        with patch(RUN, side_effect=fake):
            sc.install_shortcuts()
            assert sc.install_shortcuts() == 0  # own bindings aren't clashes
        assert fake.get(sc.MEDIA_KEYS, "custom-keybindings") == repr([TEXT, SHOT])

    def test_clash_with_custom_shortcut_skips_only_that_one(self, capsys):
        fake = FakeGsettings(
            {"/x/custom1/": {"name": "Flameshot", "binding": "<Control><Alt>s"}}
        )
        with patch(RUN, side_effect=fake):
            assert sc.install_shortcuts() == 0
        paths = fake.get(sc.MEDIA_KEYS, "custom-keybindings")
        assert TEXT in paths and SHOT not in paths
        assert "already used by custom shortcut 'Flameshot'" in capsys.readouterr().out

    def test_clash_with_builtin(self, capsys):
        builtin = (
            "org.gnome.desktop.wm.keybindings close ['<Alt><Control>c', '<Alt>F4']"
        )
        fake = FakeGsettings(builtin=builtin)
        with patch(RUN, side_effect=fake):
            sc.install_shortcuts()
        assert "already used by close" in capsys.readouterr().out
        assert TEXT not in fake.get(sc.MEDIA_KEYS, "custom-keybindings")

    def test_all_clash_returns_error(self):
        builtin = (
            "org.gnome.desktop.wm.keybindings a ['<Primary><Alt>c']\n"
            "org.gnome.desktop.wm.keybindings b ['<Primary><Alt>s']"
        )
        with patch(RUN, side_effect=FakeGsettings(builtin=builtin)):
            assert sc.install_shortcuts() == 1

    def test_gsettings_missing(self, capsys):
        with patch(RUN, side_effect=FileNotFoundError("gsettings")):
            assert sc.install_shortcuts() == 1
        assert "gsettings" in capsys.readouterr().err

    def test_uninstall_keeps_other_shortcuts(self):
        fake = FakeGsettings({"/x/custom0/": {"name": "CopyQ"}})
        with patch(RUN, side_effect=fake):
            sc.install_shortcuts()
            assert sc.uninstall_shortcuts() == 0
        assert fake.get(sc.MEDIA_KEYS, "custom-keybindings") == repr(["/x/custom0/"])
        assert fake.get(f"{sc.CUSTOM}:{TEXT}", "command") is None

    def test_uninstall_error(self):
        with patch(RUN, side_effect=CommandError("boom")):
            assert sc.uninstall_shortcuts() == 1


@pytest.mark.parametrize(
    "env,expected",
    [
        ({"XDG_CURRENT_DESKTOP": "KDE"}, "System Settings → Keyboard → Shortcuts"),
        (
            {"SWAYSOCK": "/run/s"},
            "bindsym Ctrl+Alt+s exec /usr/bin/obsidian-clipper -s",
        ),
        (
            {"HYPRLAND_INSTANCE_SIGNATURE": "x"},
            "bind = CTRL_ALT, c, exec, /usr/bin/obsidian-clipper",
        ),
        ({"XDG_CURRENT_DESKTOP": "XFCE"}, "Ctrl+Alt+S:  /usr/bin/obsidian-clipper -s"),
    ],
)
def test_other_desktops_print_steps(monkeypatch, capsys, env, expected):
    for var in (
        "HYPRLAND_INSTANCE_SIGNATURE",
        "SWAYSOCK",
        "KDE_FULL_SESSION",
        "XDG_CURRENT_DESKTOP",
    ):
        monkeypatch.delenv(var, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sc.shutil, "which", lambda name: EXE)
    with patch(RUN) as run:
        assert sc.install_shortcuts() == 0
    run.assert_not_called()  # never edits files it doesn't own
    assert expected in capsys.readouterr().out


@pytest.mark.parametrize(
    "a,b,same",
    [
        ("<Primary><Alt>c", "<Alt><Control>c", True),
        ("<Ctrl><Alt>C", "<Primary><Alt>c", True),
        ("<Primary><Alt>c", "<Primary><Shift>c", False),
    ],
)
def test_normalize_accel(a, b, same):
    assert (sc._normalize_accel(a) == sc._normalize_accel(b)) is same


def test_parse_variant_list():
    assert sc._parse_variant_list("@as []") == []
    assert sc._parse_variant_list("['a', 'b']") == ["a", "b"]
    assert sc._parse_variant_list("'<Super>s'") == ["<Super>s"]
    assert sc._parse_variant_list("uint32 5") == []


def test_cli_flag_dispatch():
    from obsidian_clipper.cli.main import main

    with patch("obsidian_clipper.cli.shortcuts.install_shortcuts", return_value=0) as i:
        assert main(["--install-shortcuts"]) == 0
    i.assert_called_once()
    with patch(
        "obsidian_clipper.cli.shortcuts.uninstall_shortcuts", return_value=0
    ) as u:
        assert main(["--uninstall-shortcuts"]) == 0
    u.assert_called_once()
