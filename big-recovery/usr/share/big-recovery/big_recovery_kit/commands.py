"""Programs a window runs without waiting for them. Each runs on a thread of its
own that lasts as long as it does: pkexec ends with the thread that started it."""

from __future__ import annotations

import gettext
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import GLib

# pkexec's own exit statuses: the person closed the password dialog, or the
# password was not an administrator's. The program did not run in either.
PKEXEC_DISMISSED = 126
PKEXEC_NOT_AUTHORIZED = 127


@dataclass(frozen=True)
class Result:
    """How a program ended; a status of -1 when it could not start."""

    status: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.status == 0

    @property
    def cancelled(self) -> bool:
        return self.status == PKEXEC_DISMISSED

    @property
    def ran(self) -> bool:
        return self.status not in (-1, PKEXEC_DISMISSED, PKEXEC_NOT_AUTHORIZED)

    @property
    def message(self) -> str:
        """What to tell the person when it did not work."""
        if self.status in (PKEXEC_DISMISSED, PKEXEC_NOT_AUTHORIZED):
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
        lambda result: done(Result(result.status, "\n".join(output), result.err)),
    )


def run_lines(
    argv: list[str],
    on_line: Callable[[str], None],
    done: Callable[[Result], None],
    merge_errors: bool = False,
) -> None:
    """Runs argv, hands on_line each line it prints as it comes, then done its
    result; with merge_errors its error lines come among the others."""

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
                GLib.idle_add(done, Result(-1, "", str(error)))
                return
            with process:
                for line in process.stdout:
                    GLib.idle_add(on_line, line.rstrip("\n"))
            errors.seek(0)
            message = errors.read().decode(errors="replace").strip()
        GLib.idle_add(done, Result(process.returncode, "", message))

    threading.Thread(target=work, daemon=True).start()
