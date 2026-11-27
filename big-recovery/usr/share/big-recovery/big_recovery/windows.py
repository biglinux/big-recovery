"""Windows of programs opened from the recovery screen, brought to the front
by KWin. Mutter and big-compositor offer other programs no way to do it."""

from __future__ import annotations

import tempfile
from pathlib import Path

from gi.repository import Gio, GLib

KWIN = "org.kde.KWin"
KWIN_SCRIPT = """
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


def kwin_running() -> bool:
    return _call(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "NameHasOwner",
        GLib.Variant("(s)", (KWIN,)),
    ).unpack()[0]


def raise_kwin(pid: int) -> None:
    """Activate the window of process pid through a KWin script."""
    name = f"big-recovery-raise-{pid}"
    with tempfile.NamedTemporaryFile(
        "w", suffix=".js", delete=False, encoding="utf-8"
    ) as script:
        script.write(KWIN_SCRIPT % pid)
    try:
        number = _call(
            KWIN,
            "/Scripting",
            "org.kde.kwin.Scripting",
            "loadScript",
            GLib.Variant("(ss)", (script.name, name)),
        ).unpack()[0]
        _call(KWIN, f"/Scripting/Script{number}", "org.kde.kwin.Script", "run", None)
        _call(
            KWIN,
            "/Scripting",
            "org.kde.kwin.Scripting",
            "unloadScript",
            GLib.Variant("(s)", (name,)),
        )
    finally:
        Path(script.name).unlink(missing_ok=True)
