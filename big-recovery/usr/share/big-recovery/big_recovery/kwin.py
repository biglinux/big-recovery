"""Brings windows of programs opened from the recovery screen to the front with
KWin. Mutter and big-compositor offer other programs no way to do it."""

from __future__ import annotations

import tempfile
from pathlib import Path

from gi.repository import Gio, GLib

NAME = "org.kde.KWin"
SCRIPT = """
for (const window of workspace.windowList()) {
    if (window.pid === %d) {
        workspace.activeWindow = window;
        break;
    }
}
"""


def _call(
    name: str, path: str, interface: str, method: str, args: GLib.Variant | None
) -> GLib.Variant:
    return Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
        name, path, interface, method, args, None, Gio.DBusCallFlags.NONE, 2000, None
    )


def running() -> bool:
    return _call(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "NameHasOwner",
        GLib.Variant("(s)", (NAME,)),
    ).unpack()[0]


def raise_window(pid: int) -> None:
    """Activates the first window of a process through a KWin script."""
    name = f"big-recovery-raise-{pid}"
    with tempfile.NamedTemporaryFile(
        "w", suffix=".js", delete=False, encoding="utf-8"
    ) as script:
        script.write(SCRIPT % pid)
    try:
        number = _call(
            NAME,
            "/Scripting",
            "org.kde.kwin.Scripting",
            "loadScript",
            GLib.Variant("(ss)", (script.name, name)),
        ).unpack()[0]
        _call(NAME, f"/Scripting/Script{number}", "org.kde.kwin.Script", "run", None)
        _call(
            NAME,
            "/Scripting",
            "org.kde.kwin.Scripting",
            "unloadScript",
            GLib.Variant("(s)", (name,)),
        )
    finally:
        Path(script.name).unlink(missing_ok=True)
