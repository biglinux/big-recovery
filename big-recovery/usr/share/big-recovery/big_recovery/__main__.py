"""big-recovery: the recovery screen started from the login screen."""

import gettext
import sys

import gi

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
        window = application.get_active_window() or RecoveryWindow(application)
        window.fullscreen()
        window.present()

    app.connect("activate", activate)
    return app.run([sys.argv[0]])


sys.exit(main())
