"""big-recovery: the recovery screen started from the login screen."""

import gettext
import sys
from ctypes import CDLL

import gi

# gtk4-layer-shell has to be loaded before GTK opens the Wayland display.
CDLL("libgtk4-layer-shell.so.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GioUnix", "2.0")
from gi.repository import Adw

gettext.textdomain("big-recovery")

from big_recovery.window import RecoveryWindow


def main() -> int:
    if sys.argv[1:] == ["--desktop"]:
        # For the session script, which starts that desktop's compositor.
        from big_recovery.desktop import last_desktop

        print(last_desktop().name)
        return 0
    app = Adw.Application(application_id="br.com.biglinux.Recovery")

    def activate(application: Adw.Application) -> None:
        window = next(
            (w for w in application.get_windows() if isinstance(w, RecoveryWindow)),
            None,
        ) or RecoveryWindow(application)
        # Fullscreen would cover the panel; without one the window fills the screen.
        if window.panel.strip is None:
            window.fullscreen()
        else:
            window.maximize()
        window.present()

    app.connect("activate", activate)
    return app.run([sys.argv[0]])


sys.exit(main())
