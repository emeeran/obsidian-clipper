"""Tests for text capture utilities."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from obsidian_clipper.capture.text import get_active_window_title, get_selected_text
from obsidian_clipper.utils.command import CommandError

RUN = "obsidian_clipper.capture.text.run_command_safely"


def ok(stdout: str) -> MagicMock:
    return MagicMock(stdout=stdout, returncode=0)


DESKTOP_VARS = (
    "HYPRLAND_INSTANCE_SIGNATURE",
    "SWAYSOCK",
    "XDG_CURRENT_DESKTOP",
    "KDE_FULL_SESSION",
)


@pytest.fixture
def x11(monkeypatch):
    for var in ("WAYLAND_DISPLAY", *DESKTOP_VARS):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")


@pytest.fixture
def wayland(monkeypatch):
    for var in DESKTOP_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")


@pytest.mark.usefixtures("x11")
class TestGetSelectedTextX11:
    @pytest.mark.parametrize(
        "stdout,expected",
        [
            ("Selected text", "Selected text"),
            ("", ""),
            ("   \n\t ", ""),
            ("Line 1\nLine 2", "Line 1\nLine 2"),
            ("Unicode: 你好 🌍 مرحبا", "Unicode: 你好 🌍 مرحبا"),
        ],
    )
    def test_xclip_output(self, stdout, expected):
        with patch(RUN, return_value=ok(stdout)):
            assert get_selected_text() == expected

    def test_xclip_first_with_primary(self):
        with patch(RUN, return_value=ok("t")) as run:
            get_selected_text()
        assert run.call_args_list[0][0][0] == ["xclip", "-o", "-selection", "primary"]

    def test_falls_back_to_wl_paste(self):
        with patch(RUN, side_effect=[CommandError("x"), ok("from wl")]) as run:
            assert get_selected_text() == "from wl"
        assert run.call_args_list[1][0][0] == ["wl-paste", "-p"]

    def test_clipboard_selection(self):
        with patch(RUN, side_effect=[FileNotFoundError(), ok("clip")]) as run:
            assert get_selected_text("clipboard") == "clip"
        assert run.call_args_list[0][0][0] == ["xclip", "-o", "-selection", "clipboard"]
        assert run.call_args_list[1][0][0] == ["wl-paste"]

    def test_all_fail(self):
        with patch(
            RUN, side_effect=[CommandError("x"), subprocess.TimeoutExpired("w", 5)]
        ):
            assert get_selected_text() == ""


@pytest.mark.usefixtures("wayland")
def test_wayland_prefers_wl_paste():
    with patch(RUN, return_value=ok("wl text")) as run:
        assert get_selected_text() == "wl text"
    assert run.call_count == 1
    assert run.call_args[0][0] == ["wl-paste", "-p"]


@pytest.mark.usefixtures("x11")
class TestActiveWindowX11:
    def test_xdotool(self):
        with patch(RUN, return_value=ok("Doc.pdf — Page 10 — Okular\n")) as run:
            assert get_active_window_title() == "Doc.pdf — Page 10 — Okular"
        assert run.call_count == 1

    @pytest.mark.parametrize(
        "effect",
        [
            CommandError("x"),
            FileNotFoundError(),
            subprocess.TimeoutExpired("x", 5),
            ok("  "),
        ],
    )
    def test_failures_give_empty(self, effect):
        kwargs = (
            {"return_value": effect}
            if isinstance(effect, MagicMock)
            else {"side_effect": effect}
        )
        with patch(RUN, **kwargs) as run:
            assert get_active_window_title() == ""
        assert run.call_count == 1  # no wasted hyprctl/swaymsg probes on X11


@pytest.mark.usefixtures("x11")
def test_gnome_on_x11_uses_xdotool_only(monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    with patch(RUN, return_value=ok("X11 Title")) as run:
        assert get_active_window_title() == "X11 Title"
    assert run.call_count == 1
    assert run.call_args[0][0][0] == "xdotool"


@pytest.mark.usefixtures("wayland")
class TestActiveWindowGnomeKde:
    def test_kde_kdotool(self, monkeypatch):
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
        with patch(RUN, return_value=ok("Okular Window\n")) as run:
            assert get_active_window_title() == "Okular Window"
        assert run.call_args[0][0] == ["kdotool", "getactivewindow", "getwindowname"]

    def test_kde_full_session_var(self, monkeypatch):
        monkeypatch.setenv("KDE_FULL_SESSION", "true")
        with patch(RUN, return_value=ok("K")) as run:
            assert get_active_window_title() == "K"
        assert run.call_args[0][0][0] == "kdotool"

    def test_gnome_focused_window_extension(self, monkeypatch):
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
        reply = """('{"title": "Paper.pdf \u2014 Evince", "wm_class": "evince"}',)"""
        with patch(RUN, return_value=ok(reply)) as run:
            assert get_active_window_title() == "Paper.pdf — Evince"
        cmd = run.call_args[0][0]
        assert cmd[:2] == ["gdbus", "call"]
        assert cmd[-1] == "org.gnome.shell.extensions.FocusedWindow.Get"

    def test_gnome_window_calls_title_in_list(self, monkeypatch):
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
        windows = """('[{"id": 1, "focus": false, "title": "Other"}, {"id": 2, "focus": true, "title": "It\\'s Mine"}]',)"""
        with patch(RUN, side_effect=[CommandError("no ext"), ok(windows)]):
            assert get_active_window_title() == "It's Mine"

    def test_gnome_window_calls_get_title(self, monkeypatch):
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
        windows = """('[{"id": 7, "focus": true, "wm_class": "firefox"}]',)"""
        with patch(
            RUN, side_effect=[CommandError("no ext"), ok(windows), ok("('Firefox',)")]
        ) as run:
            assert get_active_window_title() == "Firefox"
        assert run.call_args[0][0][-2:] == [
            "org.gnome.Shell.Extensions.Windows.GetTitle",
            "7",
        ]

    def test_gnome_no_extension_falls_back_to_xdotool(self, monkeypatch):
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
        with patch(
            RUN,
            side_effect=[CommandError("a"), CommandError("b"), ok("XWayland App")],
        ) as run:
            assert get_active_window_title() == "XWayland App"
        assert run.call_args[0][0][0] == "xdotool"

    def test_gnome_garbage_reply(self, monkeypatch):
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
        with patch(RUN, side_effect=[ok("not a variant"), ok("('not json',)"), ok("")]):
            assert get_active_window_title() == ""


class TestActiveWindowWaylandCompositors:
    def test_hyprland(self, monkeypatch):
        monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "abc")
        with patch(RUN, return_value=ok('{"title": "Hypr Window"}')) as run:
            assert get_active_window_title() == "Hypr Window"
        assert run.call_args[0][0][0] == "hyprctl"

    def test_hyprland_bad_json_falls_back_to_xdotool(self, monkeypatch):
        monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "abc")
        with patch(RUN, side_effect=[ok("not json"), ok("XWayland Title")]):
            assert get_active_window_title() == "XWayland Title"

    @pytest.mark.parametrize(
        "tree,expected",
        [
            ('{"nodes": [{"focused": true, "name": "Sway Window"}]}', "Sway Window"),
            ('{"nodes": [{"nodes": [{"focused": true, "name": "Nested"}]}]}', "Nested"),
            (
                '{"nodes": [{"focused": false}], "floating_nodes": [{"focused": true, "name": "Float"}]}',
                "Float",
            ),
        ],
    )
    def test_sway(self, monkeypatch, tree, expected):
        monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
        monkeypatch.setenv("SWAYSOCK", "/run/sway.sock")
        with patch(RUN, return_value=ok(tree)):
            assert get_active_window_title() == expected
