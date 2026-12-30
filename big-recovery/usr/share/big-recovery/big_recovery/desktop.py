"""The desktop the person logged in to last, and its own tools.

The user's journal keeps a line from each desktop's shell; the newest one
names the desktop of the last login, the one that may have just failed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import Gio, GioUnix, GLib

from big_recovery_kit.commands import launch_context


@dataclass(frozen=True)
class Desktop:
    name: str
    journal_match: str  # a journalctl match for a line logged in its sessions
    network: tuple[tuple[str, ...], ...]  # commands, the first installed one runs
    files: tuple[tuple[str, ...], ...]
    terminal: tuple[tuple[str, ...], ...]
    settings: tuple[tuple[str, ...], ...]
    # The desktop's ready-made layouts, chosen with one click.
    layouts: tuple[tuple[str, ...], ...]


NETWORK_FALLBACK = (("nm-connection-editor",),)
# GNOME's settings exit at once unless the session names itself GNOME.
GNOME_SETTINGS = "XDG_CURRENT_DESKTOP=GNOME"

KDE = Desktop(
    name="kde",
    journal_match="_SYSTEMD_USER_UNIT=plasma-plasmashell.service",
    network=(("kcmshell6", "kcm_networkmanagement"),),
    files=(("dolphin",),),
    terminal=(("konsole",),),
    settings=(("systemsettings",),),
    layouts=(("XDG_CURRENT_DESKTOP=KDE", "big-theme-gui"),),
)
GNOME = Desktop(
    name="gnome",
    journal_match="SYSLOG_IDENTIFIER=gnome-shell",
    network=((GNOME_SETTINGS, "gnome-control-center", "wifi"),),
    files=(("nautilus",),),
    terminal=(("ptyxis",), ("kgx",), ("gnome-terminal",)),
    settings=((GNOME_SETTINGS, "gnome-control-center"),),
    # Without GNOME Shell, Big GNOME Center keeps the layout for the next login.
    layouts=(("big-gnome-center",),),
)
BIGDESKTOP = Desktop(
    name="bigdesktop",
    # bigshell-session logs to the journal only from a terminal (greetd), so
    # the user manager's own line for starting the shell marks the login.
    journal_match="USER_UNIT=bigshell-hosted.service",
    # bigshell-settings opens only inside a running BigDesktop shell, which
    # the recovery session does not start. Without another desktop's window,
    # NetworkManager's own nmtui lists the Wi-Fi networks to join.
    network=(
        ("kcmshell6", "kcm_networkmanagement"),
        (GNOME_SETTINGS, "gnome-control-center", "wifi"),
        ("bigterminal", "--close-after-execute", "-e", "nmtui", "connect"),
    ),
    files=(("bigfiles",), ("nautilus",), ("dolphin",)),
    terminal=(("bigterminal",), ("kgx",), ("konsole",)),
    settings=((GNOME_SETTINGS, "gnome-control-center"), ("systemsettings",)),
    # Its Looks open only inside the running shell, as its settings do.
    layouts=(),
)
DESKTOPS = (KDE, GNOME, BIGDESKTOP)
# Installed desktops by the program that starts them, for an account whose
# journal holds none of them yet (a first login that failed).
SESSION_PROGRAMS = {
    KDE: "startplasma-wayland",
    GNOME: "gnome-shell",
    BIGDESKTOP: "bigshell-session",
}


def _last_seen(desktop: Desktop) -> int:
    """Microseconds since the epoch of the desktop's newest journal line, 0 for none."""
    try:
        result = subprocess.run(
            [
                "journalctl",
                "--user",
                "-n",
                "1",
                "-o",
                "json",
                "--output-fields=__REALTIME_TIMESTAMP",
                desktop.journal_match,
            ],
            capture_output=True,
            check=False,
            encoding="utf-8",
            timeout=10,
        )
    except OSError, subprocess.TimeoutExpired:
        return 0
    for line in result.stdout.splitlines():
        try:
            return int(json.loads(line)["__REALTIME_TIMESTAMP"])
        except ValueError, KeyError:
            continue
    return 0


def last_desktop() -> Desktop:
    """The desktop of the last login; the session script hands on its answer."""
    known = os.environ.get("BIG_RECOVERY_DESKTOP")
    for desktop in DESKTOPS:
        if desktop.name == known:
            return desktop
    seen = {desktop: _last_seen(desktop) for desktop in DESKTOPS}
    newest = max(seen, key=seen.get)
    if seen[newest]:
        return newest
    installed = [d for d in DESKTOPS if shutil.which(SESSION_PROGRAMS[d])]
    return installed[0] if installed else KDE


Started = Callable[[int, tuple[str, ...]], None] | None
Ended = Callable[[int], None] | None


def installed(
    commands: tuple[tuple[str, ...], ...],
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """The first installed command, split into its NAME=value words and its argv."""
    for command in commands:
        program = next(i for i, word in enumerate(command) if "=" not in word)
        if shutil.which(command[program]):
            return command[:program], command[program:]
    return None


def launch(
    commands: tuple[tuple[str, ...], ...],
    started: Started = None,
    ended: Ended = None,
) -> bool:
    """Start the first installed command with an activation token, so the
    compositor brings its window to the front; False when none is installed.
    A command may start with NAME=value words, set for that program only.
    started and ended hear of the program's process."""
    found = installed(commands)
    if found is None:
        return False
    assignments, argv = found
    info = Gio.AppInfo.create_from_commandline(
        " ".join(GLib.shell_quote(arg) for arg in argv),
        None,
        Gio.AppInfoCreateFlags.NONE,
    )
    context = launch_context()
    for assignment in assignments:
        name, value = assignment.split("=", 1)
        context.setenv(name, value)
    # No session manager adopts our orphans, and pkexec refuses to run once
    # reparented to PID 1, so the child stays ours and is reaped here.
    info.launch_uris_as_manager(
        [],
        context,
        GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.DO_NOT_REAP_CHILD,
        None,
        None,
        lambda _info, pid, _data: _watch_child(pid, argv, started, ended),
        None,
    )
    return True


def _watch_child(
    pid: int, argv: tuple[str, ...], started: Started, ended: Ended
) -> None:
    if started:
        started(pid, argv)

    def exited(*_: object) -> None:
        if ended:
            ended(pid)

    GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, exited)


def app_info(argv: tuple[str, ...]) -> Gio.AppInfo | None:
    """The menu entry that runs exactly argv, for its name and icon. KDE names
    a settings module's entry after the module kcmshell6 is given."""
    if argv[0] == "kcmshell6" and len(argv) == 2:
        try:
            return GioUnix.DesktopAppInfo.new(f"{argv[1]}.desktop")
        except TypeError:
            return None  # no such entry
    for info in Gio.AppInfo.get_all():
        try:
            ok, words = GLib.shell_parse_argv(info.get_commandline() or "")
        except GLib.Error:
            continue
        if ok and tuple(w for w in words if not w.startswith("%")) == argv:
            return info
    return None


def tools(desktop: Desktop, kind: str) -> tuple[tuple[str, ...], ...]:
    """The desktop's own commands of a kind ("network", "files", "terminal",
    "settings"), then those of the other desktops, which may be installed too."""
    commands = dict.fromkeys(getattr(desktop, kind))
    for other in DESKTOPS:
        commands.update(dict.fromkeys(getattr(other, kind)))
    return tuple(commands)


def open_network(
    desktop: Desktop, started: Started = None, ended: Ended = None
) -> bool:
    return launch(tools(desktop, "network"), started, ended) or launch(
        NETWORK_FALLBACK, started, ended
    )
