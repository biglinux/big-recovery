"""What the recovery screen changes, and the facts it shows before it does."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib

from big_recovery.desktop import BIGDESKTOP, GNOME, KDE, Desktop

ROOT_HELPER = "/usr/lib/big-recovery/root-helper"
MODULES = Path("/usr/lib/modules")
SAFE_GRAPHICS_SCRIPT = Path("/etc/grub.d/11_big-driver-manager-safe-graphics")
CONFIG = Path(GLib.get_user_config_dir())


# pkexec's own exit statuses: the person closed the password dialog, or the
# password was not an administrator's.
PKEXEC_DISMISSED = 126
PKEXEC_NOT_AUTHORIZED = 127


def run_root(
    args: list[str], on_line: Callable[[str], None], on_done: Callable[[int], None]
) -> None:
    """Run the root helper through pkexec, line by line, without blocking the
    UI. on_done always gets the exit status, -1 when it could not start."""
    try:
        process = Gio.Subprocess.new(
            ["pkexec", ROOT_HELPER, *args],
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE,
        )
    except GLib.Error as error:
        on_line(error.message)
        on_done(-1)
        return
    stream = Gio.DataInputStream.new(process.get_stdout_pipe())

    def finished(proc: Gio.Subprocess, result: Gio.AsyncResult) -> None:
        proc.wait_finish(result)
        on_done(proc.get_exit_status())

    def read(source: Gio.DataInputStream, result: Gio.AsyncResult) -> None:
        # Package scripts may print anything: a line that is not UTF-8 is
        # skipped, never the end of reading, or pacman would block on a full
        # pipe while holding its lock. None is the end of the output.
        try:
            line, _length = source.read_line_finish_utf8(result)
        except GLib.Error:
            line = ""
        if line is None:
            process.wait_async(None, finished)
            return
        on_line(line)
        source.read_line_async(GLib.PRIORITY_DEFAULT, None, read)

    stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read)


def kernels(modules: Path = MODULES) -> list[tuple[str, bool]]:
    """(release, running) of each installed kernel, newest release first; the
    root helper finds its GRUB entry."""
    running = os.uname().release
    releases = sorted((p.parent.name for p in modules.glob("*/vmlinuz")), reverse=True)
    return [(release, release == running) for release in releases]


def safe_graphics_available(script: Path = SAFE_GRAPHICS_SCRIPT) -> bool:
    """big-driver-manager-cli's GRUB entry without GPU drivers is installed."""
    return script.exists()


def reset_display(desktop: Desktop) -> list[Path]:
    """Return the screen to its recommended size: remove the saved monitor
    layout, scale and zoom of the given desktop. Returns what was removed."""
    removed = []
    candidates = {
        KDE: [
            CONFIG / "kwinoutputconfig.json",
            Path(GLib.get_user_data_dir()) / "kscreen",
        ],
        GNOME: [CONFIG / "monitors.xml"],
        BIGDESKTOP: [CONFIG / "big-screens"],
    }[desktop]
    for path in candidates:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
            removed.append(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
            removed.append(path)
    if desktop is KDE:
        for args in (
            [
                "--file",
                "kdeglobals",
                "--group",
                "KScreen",
                "--key",
                "ScaleFactor",
                "--delete",
            ],
            [
                "--file",
                "kdeglobals",
                "--group",
                "KScreen",
                "--key",
                "ScreenScaleFactors",
                "--delete",
            ],
            [
                "--file",
                "kwinrc",
                "--group",
                "Plugins",
                "--key",
                "zoomEnabled",
                "--delete",
            ],
            [
                "--file",
                "kwinrc",
                "--group",
                "Effect-zoom",
                "--key",
                "InitialZoom",
                "--delete",
            ],
        ):
            subprocess.run(["kwriteconfig6", *args], check=True, timeout=10)
    elif desktop is GNOME:
        subprocess.run(
            [
                "gsettings",
                "reset",
                "org.gnome.desktop.a11y.applications",
                "screen-magnifier-enabled",
            ],
            check=True,
            timeout=10,
        )
        subprocess.run(
            [
                "gsettings",
                "reset",
                "org.gnome.desktop.interface",
                "text-scaling-factor",
            ],
            check=True,
            timeout=10,
        )
    return removed
