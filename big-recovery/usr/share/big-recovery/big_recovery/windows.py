"""Windows of programs opened from the recovery screen, brought to the front
by the compositor that draws them."""

from __future__ import annotations

import tempfile
from pathlib import Path

from gi.repository import Gio, GLib

KWIN_SCRIPT = """
for (const window of workspace.windowList()) {
    if (window.pid === %d) {
        workspace.activeWindow = window;
        break;
    }
}
"""


def raise_kwin(pid: int) -> bool:
    """Activate the window of process pid through a KWin script; False when
    KWin does not answer."""
    name = f"big-recovery-raise-{pid}"
    with tempfile.NamedTemporaryFile(
        "w", suffix=".js", delete=False, encoding="utf-8"
    ) as script:
        script.write(KWIN_SCRIPT % pid)
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)

        def call(
            path: str, interface: str, method: str, args: GLib.Variant | None
        ) -> GLib.Variant:
            return bus.call_sync(
                "org.kde.KWin",
                path,
                interface,
                method,
                args,
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )

        number = call(
            "/Scripting",
            "org.kde.kwin.Scripting",
            "loadScript",
            GLib.Variant("(ss)", (script.name, name)),
        ).unpack()[0]
        call(f"/Scripting/Script{number}", "org.kde.kwin.Script", "run", None)
        call(
            "/Scripting",
            "org.kde.kwin.Scripting",
            "unloadScript",
            GLib.Variant("(s)", (name,)),
        )
        return True
    except GLib.Error:
        return False
    finally:
        Path(script.name).unlink(missing_ok=True)
