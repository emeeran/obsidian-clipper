"""Desktop-environment detection and standard XDG locations."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "obsidian-clipper"


def config_dir() -> Path:
    """Return ``$XDG_CONFIG_HOME/obsidian-clipper`` (default ``~/.config/...``)."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME


def state_dir() -> Path:
    """Return ``$XDG_STATE_HOME/obsidian-clipper`` (default ``~/.local/state/...``)."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / APP_NAME


def detect_display_server() -> str:
    """Detect the current display server: 'x11', 'wayland', or 'unknown'."""
    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session_type in ("x11", "wayland"):
        return session_type
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def detect_compositor() -> str | None:
    """Detect a Wayland compositor that needs its own tools.

    Returns 'hyprland', 'sway', 'gnome', 'kde' or None. GNOME and KDE are
    reported only in Wayland sessions: on X11 the generic tools work there.
    """
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if os.environ.get("SWAYSOCK"):
        return "sway"
    if detect_display_server() != "wayland":
        return None
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    if "KDE" in desktops or os.environ.get("KDE_FULL_SESSION"):
        return "kde"
    if "GNOME" in desktops:
        return "gnome"
    return None
