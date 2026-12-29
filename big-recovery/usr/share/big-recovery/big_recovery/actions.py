"""What the recovery screen changes, and the facts it shows before it does."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from gi.repository import GLib

from big_recovery.desktop import BIGDESKTOP, GNOME, KDE, Desktop
from big_recovery_kit import commands

ROOT_HELPER = "/usr/lib/big-recovery/root-helper"
MODULES = Path("/usr/lib/modules")
SAFE_GRAPHICS_SCRIPT = Path("/etc/grub.d/11_big-driver-manager-safe-graphics")
CONFIG = Path(GLib.get_user_config_dir())
DATA = Path(GLib.get_user_data_dir())

# What each desktop keeps of the monitor layout, scale and zoom: its files, and
# the commands that return its own settings to their defaults.
DISPLAY_FILES = {
    KDE: (CONFIG / "kwinoutputconfig.json", DATA / "kscreen"),
    GNOME: (CONFIG / "monitors.xml",),
    BIGDESKTOP: (CONFIG / "big-screens",),
}
DISPLAY_SETTINGS = {
    KDE: tuple(
        ("kwriteconfig6", "--file", file, "--group", group, "--key", key, "--delete")
        for file, group, key in (
            ("kdeglobals", "KScreen", "ScaleFactor"),
            ("kdeglobals", "KScreen", "ScreenScaleFactors"),
            ("kwinrc", "Plugins", "zoomEnabled"),
            ("kwinrc", "Effect-zoom", "InitialZoom"),
        )
    ),
    GNOME: tuple(
        ("gsettings", "reset", schema, key)
        for schema, key in (
            ("org.gnome.desktop.a11y.applications", "screen-magnifier-enabled"),
            ("org.gnome.desktop.interface", "text-scaling-factor"),
        )
    ),
    BIGDESKTOP: (),
}


def run_root(
    args: list[str],
    on_line: Callable[[str], None],
    done: Callable[[commands.Result], None],
) -> None:
    commands.run_lines(["pkexec", ROOT_HELPER, *args], on_line, done, merge_errors=True)


def _by_number(release: str) -> list[tuple[int, str]]:
    """Orders 6.9 before 6.18."""
    return [
        (int(number or 0), text)
        for number, text in re.findall(r"([0-9]+)|([^0-9]+)", release)
    ]


def kernels(modules: Path = MODULES) -> list[tuple[str, bool]]:
    """(release, running) of each installed kernel, newest release first; the
    root helper finds its GRUB entry."""
    running = os.uname().release
    releases = sorted(
        (p.parent.name for p in modules.glob("*/vmlinuz")),
        key=_by_number,
        reverse=True,
    )
    return [(release, release == running) for release in releases]


def safe_graphics_available(script: Path = SAFE_GRAPHICS_SCRIPT) -> bool:
    """big-driver-manager-cli's GRUB entry without GPU drivers is installed."""
    return script.exists()


def reset_display(desktop: Desktop) -> None:
    """Return the screen to its recommended size at the next login."""
    for path in DISPLAY_FILES[desktop]:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    for command in DISPLAY_SETTINGS[desktop]:
        subprocess.run(command, check=True, timeout=10)
