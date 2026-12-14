"""Register global keyboard shortcuts with the desktop.

GNOME (X11 or Wayland) is configured directly through ``gsettings``. Other
desktops keep shortcuts in files or UIs they own, so for KDE Plasma, Sway and
Hyprland this prints the exact steps instead of editing them.
"""

from __future__ import annotations

import ast
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass

from ..utils.command import CommandError, run_command_safely
from ..utils.platform import detect_compositor

MEDIA_KEYS = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM = f"{MEDIA_KEYS}.custom-keybinding"
CUSTOM_BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
# Schemas whose keys hold built-in GNOME shortcuts, checked for clashes.
_BUILTIN_SCHEMAS = (
    "org.gnome.desktop.wm.keybindings",
    "org.gnome.shell.keybindings",
    "org.gnome.mutter.keybindings",
    "org.gnome.mutter.wayland.keybindings",
    MEDIA_KEYS,
)


@dataclass(frozen=True)
class Shortcut:
    slug: str
    name: str
    args: str
    key: str  # bound with Ctrl+Alt

    @property
    def gnome_accel(self) -> str:
        return f"<Primary><Alt>{self.key}"

    @property
    def label(self) -> str:
        return f"Ctrl+Alt+{self.key.upper()}"

    @property
    def gnome_path(self) -> str:
        return f"{CUSTOM_BASE}obsidian-clipper-{self.slug}/"


SHORTCUTS = (
    Shortcut("text", "Obsidian Clipper: capture text", "", "c"),
    Shortcut("screenshot", "Obsidian Clipper: screenshot + OCR", "-s", "s"),
)


def _executable() -> str:
    """Absolute path of obsidian-clipper, so launchers don't depend on $PATH."""
    return shutil.which("obsidian-clipper") or "obsidian-clipper"


def _command(shortcut: Shortcut) -> str:
    return " ".join(filter(None, [shlex.quote(_executable()), shortcut.args]))


def detect_desktop() -> str | None:
    """'gnome', 'kde', 'sway', 'hyprland' or None — X11 or Wayland."""
    compositor = detect_compositor()
    if compositor in ("sway", "hyprland"):
        return compositor
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    if "KDE" in desktops or os.environ.get("KDE_FULL_SESSION"):
        return "kde"
    if "GNOME" in desktops:
        return "gnome"
    return None


# -- GNOME ----------------------------------------------------------------------


def _gsettings(*args: str) -> str:
    return str(
        run_command_safely(["gsettings", *args], timeout=5, check=True).stdout
    ).strip()


def _parse_variant_list(text: str) -> list[str]:
    """Parse gsettings' ``['a', 'b']`` / ``@as []`` output."""
    text = text.removeprefix("@as").strip()
    try:
        value = ast.literal_eval(text) if text else []
    except (ValueError, SyntaxError):
        return []
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _normalize_accel(accel: str) -> tuple[frozenset[str], str]:
    """Compare accelerators regardless of modifier order or Control/Primary."""
    accel = accel.lower()
    mods = re.findall(r"<(\w+)>", accel)
    key = re.sub(r"<\w+>", "", accel)
    aliases = {"control": "primary", "ctrl": "primary", "ctl": "primary", "mod1": "alt"}
    return frozenset(aliases.get(m, m) for m in mods), key


def _gnome_bindings(own_paths: set[str]) -> dict[tuple[frozenset[str], str], str]:
    """Map every accelerator GNOME already uses to a description of its owner."""
    used: dict[tuple[frozenset[str], str], str] = {}
    for schema in _BUILTIN_SCHEMAS:
        try:
            listing = _gsettings("list-recursively", schema)
        except (CommandError, subprocess.SubprocessError, OSError):
            continue  # schema not installed on this GNOME version
        for line in listing.splitlines():
            parts = line.split(" ", 2)
            if len(parts) != 3:
                continue
            for accel in _parse_variant_list(parts[2]):
                if accel.startswith("<") or len(accel) == 1:
                    used.setdefault(_normalize_accel(accel), f"{parts[1]} ({schema})")
    for path in _parse_variant_list(
        _gsettings("get", MEDIA_KEYS, "custom-keybindings")
    ):
        if path in own_paths:
            continue
        binding = _parse_variant_list(_gsettings("get", f"{CUSTOM}:{path}", "binding"))
        if binding and binding[0]:
            name = _parse_variant_list(_gsettings("get", f"{CUSTOM}:{path}", "name"))
            used[_normalize_accel(binding[0])] = (
                f"custom shortcut '{(name or [path])[0]}'"
            )
    return used


def _install_gnome() -> int:
    own = {s.gnome_path for s in SHORTCUTS}
    try:
        used = _gnome_bindings(own)
        paths = _parse_variant_list(_gsettings("get", MEDIA_KEYS, "custom-keybindings"))
    except (CommandError, subprocess.SubprocessError, OSError) as e:
        print(f"Could not read GNOME settings with gsettings: {e}", file=sys.stderr)
        return 1

    installed = 0
    for shortcut in SHORTCUTS:
        owner = used.get(_normalize_accel(shortcut.gnome_accel))
        if owner:
            print(
                f"✗ {shortcut.label} is already used by {owner}; skipped "
                f"'{shortcut.name}'. Free that key, or add the command "
                f"'{_command(shortcut)}' under Settings → Keyboard → "
                "Custom Shortcuts with another key."
            )
            continue
        target = f"{CUSTOM}:{shortcut.gnome_path}"
        _gsettings("set", target, "name", shortcut.name)
        _gsettings("set", target, "command", _command(shortcut))
        _gsettings("set", target, "binding", shortcut.gnome_accel)
        if shortcut.gnome_path not in paths:
            paths.append(shortcut.gnome_path)
            # GNOME only honours custom shortcuts listed here.
            _gsettings("set", MEDIA_KEYS, "custom-keybindings", repr(paths))
        print(f"✓ {shortcut.label}  →  {_command(shortcut)}")
        installed += 1

    if installed:
        print("\nChange the keys any time in Settings → Keyboard → Custom Shortcuts.")
    return 0 if installed else 1


def _uninstall_gnome() -> int:
    try:
        paths = _parse_variant_list(_gsettings("get", MEDIA_KEYS, "custom-keybindings"))
        kept = [p for p in paths if p not in {s.gnome_path for s in SHORTCUTS}]
        if kept != paths:
            _gsettings("set", MEDIA_KEYS, "custom-keybindings", repr(kept))
        for shortcut in SHORTCUTS:
            for key in ("name", "command", "binding"):
                _gsettings("reset", f"{CUSTOM}:{shortcut.gnome_path}", key)
    except (CommandError, subprocess.SubprocessError, OSError) as e:
        print(f"Could not update GNOME settings with gsettings: {e}", file=sys.stderr)
        return 1
    print("✓ Removed the Obsidian Clipper shortcuts.")
    return 0


# -- other desktops -------------------------------------------------------------


def _manual_steps(desktop: str | None) -> str:
    if desktop == "kde":
        lines = [
            "KDE Plasma: System Settings → Keyboard → Shortcuts → Add New → "
            "Command or Script, then add:",
        ]
        lines += [f"  {s.label}:  {_command(s)}" for s in SHORTCUTS]
        return "\n".join(lines)
    if desktop == "sway":
        lines = ["Add to ~/.config/sway/config, then reload (Mod+Shift+C):"]
        lines += [f"  bindsym Ctrl+Alt+{s.key} exec {_command(s)}" for s in SHORTCUTS]
        return "\n".join(lines)
    if desktop == "hyprland":
        lines = ["Add to ~/.config/hypr/hyprland.conf (reloads automatically):"]
        lines += [f"  bind = CTRL_ALT, {s.key}, exec, {_command(s)}" for s in SHORTCUTS]
        return "\n".join(lines)
    lines = ["Bind these commands to global shortcuts in your desktop's settings:"]
    lines += [f"  {s.label}:  {_command(s)}" for s in SHORTCUTS]
    return "\n".join(lines)


def install_shortcuts() -> int:
    """Register the text and screenshot shortcuts, or explain how to."""
    desktop = detect_desktop()
    if desktop == "gnome":
        return _install_gnome()
    print(_manual_steps(desktop))
    return 0


def uninstall_shortcuts() -> int:
    """Remove the shortcuts that install_shortcuts registered (GNOME only)."""
    if detect_desktop() == "gnome":
        return _uninstall_gnome()
    print(
        "Only GNOME shortcuts are registered automatically; remove others "
        "where you added them."
    )
    return 0
