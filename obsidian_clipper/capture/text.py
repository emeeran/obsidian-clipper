"""Text capture: selected text and active-window title."""

from __future__ import annotations

import ast
import json
import logging
import subprocess
from collections.abc import Callable

from ..utils.command import CommandError, run_command_safely
from ..utils.platform import detect_compositor, detect_display_server

logger = logging.getLogger(__name__)


def _run(cmd: list[str]) -> str:
    """Run *cmd* and return stripped stdout, or "" if missing/failed."""
    try:
        return run_command_safely(cmd, timeout=5, check=True).stdout.strip()
    except FileNotFoundError:
        logger.debug("%s not installed", cmd[0])
    except (CommandError, subprocess.TimeoutExpired, OSError):
        pass
    return ""


def get_selected_text(selection: str = "primary") -> str:
    """Return highlighted text from the primary selection (default) or clipboard.

    Uses wl-paste on Wayland and xclip on X11, trying the other tool only as
    a fallback (e.g. XWayland apps).
    """
    xclip = ["xclip", "-o", "-selection", selection]
    wl_paste = ["wl-paste"] + (["-p"] if selection == "primary" else [])
    order = (
        [wl_paste, xclip] if detect_display_server() == "wayland" else [xclip, wl_paste]
    )
    for cmd in order:
        text = _run(cmd)
        if text:
            return text
    return ""


def _xdotool_title() -> str:
    return _run(["xdotool", "getactivewindow", "getwindowname"])


def _hyprctl_title() -> str:
    out = _run(["hyprctl", "activewindow", "-j"])
    try:
        return str(json.loads(out).get("title", "")).strip() if out else ""
    except (json.JSONDecodeError, AttributeError):
        return ""


def _find_focused(node: dict) -> str:
    if node.get("focused"):
        return str(node.get("name") or "")
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        title = _find_focused(child)
        if title:
            return title
    return ""


def _swaymsg_title() -> str:
    out = _run(["swaymsg", "-t", "get_tree"])
    try:
        return _find_focused(json.loads(out)).strip() if out else ""
    except (json.JSONDecodeError, AttributeError):
        return ""


def _kdotool_title() -> str:
    """KDE Plasma (Wayland): kdotool, an xdotool clone that talks to KWin."""
    return _run(["kdotool", "getactivewindow", "getwindowname"])


def _gdbus_shell_call(object_path: str, method: str, *args: str) -> str:
    """Call a GNOME Shell extension's D-Bus method; return its string result.

    gdbus prints the reply as a GVariant tuple such as ``('[{...}]',)``.
    """
    out = _run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.gnome.Shell",
            "--object-path",
            object_path,
            "--method",
            method,
            *args,
        ]
    )
    try:
        value = ast.literal_eval(out) if out else ()
    except (ValueError, SyntaxError):
        return ""
    return (
        value[0]
        if isinstance(value, tuple) and value and isinstance(value[0], str)
        else ""
    )


def _gnome_focused_window_title() -> str:
    """GNOME: the "Focused Window D-Bus" extension."""
    out = _gdbus_shell_call(
        "/org/gnome/shell/extensions/FocusedWindow",
        "org.gnome.shell.extensions.FocusedWindow.Get",
    )
    try:
        return str(json.loads(out).get("title") or "").strip() if out else ""
    except (json.JSONDecodeError, AttributeError):
        return ""


def _gnome_window_calls_title() -> str:
    """GNOME: the "Window Calls" extension.

    Older versions put the title in List(); newer ones need GetTitle(id).
    """
    path = "/org/gnome/Shell/Extensions/Windows"
    iface = "org.gnome.Shell.Extensions.Windows"
    out = _gdbus_shell_call(path, f"{iface}.List")
    try:
        windows = json.loads(out) if out else []
        focused = next(w for w in windows if isinstance(w, dict) and w.get("focus"))
    except (json.JSONDecodeError, TypeError, StopIteration):
        return ""
    if focused.get("title"):
        return str(focused["title"]).strip()
    if "id" not in focused:
        return ""
    return _gdbus_shell_call(path, f"{iface}.GetTitle", str(focused["id"])).strip()


def get_active_window_title() -> str:
    """Return the active window's title, or "" if unavailable.

    Queries only the tools for the running compositor (Hyprland, Sway, KDE,
    GNOME) and falls back to xdotool (X11 / XWayland windows).
    """
    getters_by_compositor: dict[str | None, list[Callable[[], str]]] = {
        "hyprland": [_hyprctl_title],
        "sway": [_swaymsg_title],
        "kde": [_kdotool_title],
        "gnome": [_gnome_focused_window_title, _gnome_window_calls_title],
    }
    getters = getters_by_compositor.get(detect_compositor(), []) + [_xdotool_title]
    for getter in getters:
        title = getter()
        if title:
            return title
    return ""
