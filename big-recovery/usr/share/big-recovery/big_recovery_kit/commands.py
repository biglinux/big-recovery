"""Programs a window runs without waiting for them. Each runs on a thread of its
own that lasts as long as it does: pkexec ends with the thread that started it."""

from __future__ import annotations

import gettext
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace

from gi.repository import Gdk, Gio, GLib

# pkexec's own exit statuses: the person closed the password dialog, or the
# password was not an administrator's. The program did not run in either.
PKEXEC_DISMISSED = 126
PKEXEC_NOT_AUTHORIZED = 127


def launch_context() -> Gio.AppLaunchContext:
    """With the token that lets the started program's window come to the front.
    GIO asks for one only with startup notification, which GDK takes from a
    desktop file: these commands have none, and it would warn at each start."""
    context = Gdk.Display.get_default().get_app_launch_context()
    if token := context.get_startup_notify_id(None, []):
        context.setenv("XDG_ACTIVATION_TOKEN", token)
    return context


@dataclass(frozen=True)
class Result:
    """How a program ended; a status of -1 when it could not start."""

    status: int
    out: str
    err: str
    through_pkexec: bool = False

    @property
    def ok(self) -> bool:
        return self.status == 0

    @property
    def cancelled(self) -> bool:
        return self.through_pkexec and self.status == PKEXEC_DISMISSED

    @property
    def ran(self) -> bool:
        return self.status != -1 and not self.refused

    @property
    def refused(self) -> bool:
        return self.through_pkexec and self.status in (
            PKEXEC_DISMISSED,
            PKEXEC_NOT_AUTHORIZED,
        )

    @property
    def message(self) -> str:
        """What to tell the person when it did not work."""
        if self.refused:
            return gettext.dgettext(
                "big-recovery",
                "This needs the password of an administrator of this computer.",
            )
        return self.err


def run(argv: list[str], done: Callable[[Result], None]) -> None:
    """Runs argv and hands done its result."""
    output: list[str] = []
    run_lines(
        argv,
        output.append,
        lambda result: done(replace(result, out="\n".join(output))),
    )


def run_lines(
    argv: list[str],
    on_line: Callable[[str], None],
    done: Callable[[Result], None],
    merge_errors: bool = False,
) -> None:
    """Runs argv, hands on_line each line it prints as it comes, then done its
    result; with merge_errors its error lines come among the others."""

    through_pkexec = argv[0] == "pkexec"

    def work() -> None:
        with tempfile.TemporaryFile() as errors:
            try:
                process = subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT if merge_errors else errors,
                    encoding="utf-8",
                    errors="replace",
                )
            except OSError as error:
                GLib.idle_add(done, Result(-1, "", str(error), through_pkexec))
                return
            with process:
                for line in process.stdout:
                    GLib.idle_add(on_line, line.rstrip("\n"))
            errors.seek(0)
            message = errors.read().decode(errors="replace").strip()
        GLib.idle_add(done, Result(process.returncode, "", message, through_pkexec))

    threading.Thread(target=work, daemon=True).start()
