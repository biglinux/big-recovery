"""What the recovery screen changes, and the facts it shows before it does."""

from __future__ import annotations

import errno
import os
import re
import secrets
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib

from big_recovery import checks
from big_recovery.desktop import BIGDESKTOP, GNOME, KDE, Desktop

ROOT_HELPER = "/usr/lib/big-recovery/root-helper"
PACKAGE_CACHE = Path("/var/cache/pacman/pkg")
PACMAN_LOCAL = Path("/var/lib/pacman/local")
JOURNAL = Path("/var/log/journal")
MODULES = Path("/usr/lib/modules")
SAFE_GRAPHICS_SCRIPT = Path("/etc/grub.d/11_big-driver-manager-safe-graphics")
HOME = Path.home()
USER_CACHE = Path(GLib.get_user_cache_dir())
TRASH = Path(GLib.get_user_data_dir()) / "Trash"
CONFIG = Path(GLib.get_user_config_dir())
PACKAGE_SUFFIX = re.compile(r"-(x86_64|any|i686|aarch64)\.pkg\.tar\.[a-z0-9]+$")
JOURNAL_KEEP_SECONDS = 7 * 24 * 3600


def tree_size(path: Path) -> int:
    """Bytes under a directory, without following links; unreadable parts count 0."""
    total = 0
    for root, dirs, files in os.walk(path, onerror=None):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def removable_package_cache(
    cache: Path = PACKAGE_CACHE, local: Path = PACMAN_LOCAL
) -> int:
    """Bytes of cached packages that are not the installed version (pacman -Sc)."""
    try:
        installed = {entry.name for entry in local.iterdir()}
        files = list(cache.iterdir())
    except OSError:
        return 0
    total = 0
    for file in files:
        stem = PACKAGE_SUFFIX.sub("", file.name)
        if stem == file.name or stem in installed:
            continue
        try:
            total += file.stat().st_size
        except OSError:
            continue
    return total


def old_journal(journal: Path = JOURNAL, now: float | None = None) -> int:
    """Bytes of archived journal files older than the 7 days the vacuum keeps."""
    now = now or time.time()
    total = 0
    for file in journal.glob("*/*@*.journal*"):
        try:
            stat = file.stat()
        except OSError:
            continue
        if now - stat.st_mtime > JOURNAL_KEEP_SECONDS:
            total += stat.st_size
    return total


def empty_dir(path: Path) -> None:
    """Delete what a directory holds, keeping the directory itself. What a
    running program writes into it meanwhile stays: the recovery session's own
    compositor refills its shader cache while the cache is emptied."""

    def written_meanwhile(_function: object, _path: str, error: BaseException) -> None:
        if not (
            isinstance(error, OSError)
            and error.errno in (errno.ENOENT, errno.ENOTEMPTY)
        ):
            raise error

    if not path.is_dir():
        return
    for entry in path.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, onexc=written_meanwhile)
        else:
            entry.unlink(missing_ok=True)


def empty_trash(trash: Path = TRASH) -> None:
    empty_dir(trash / "files")
    empty_dir(trash / "info")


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


def help_code() -> str:
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "BR-" + "".join(secrets.choice(alphabet) for _ in range(5))


def _first_line(argv: list[str]) -> str:
    try:
        result = subprocess.run(
            argv, capture_output=True, check=False, encoding="utf-8", timeout=15
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip()


def report(code: str, desktop: Desktop, findings: list[checks.Finding]) -> str:
    """A summary someone helping can read on a phone: what the checks found,
    the graphics hardware and the last boot's errors. The person sees all of
    it before it leaves the screen."""
    release = _first_line(["sh", "-c", '. /etc/os-release && echo "$PRETTY_NAME"'])
    lines = [
        f"Big Recovery {code}",
        f"{release} | kernel {os.uname().release} | {desktop.name}",
        "Problemas: " + (", ".join(f.kind for f in findings) or "nenhum detectado"),
    ]
    graphics = _first_line(["inxi", "-G", "-z", "-c0", "--tty"])
    if graphics:
        lines.append(graphics)
    errors = _first_line(
        ["journalctl", "-b", "-1", "-p", "err", "-n", "15", "-o", "cat", "--no-pager"]
    )
    if errors:
        lines += ["Erros do último início:", errors]
    return "\n".join(lines)
