"""The Free Up Space window, over space.py and the big-free-space command."""

import gettext
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw

gettext.textdomain("big-free-space")

from big_free_space.window import FreeSpaceWindow


def main() -> int:
    app = Adw.Application(application_id="br.com.biglinux.FreeSpace")

    def activate(application: Adw.Application) -> None:
        window = application.get_active_window() or FreeSpaceWindow(application)
        window.present()

    app.connect("activate", activate)
    return app.run(sys.argv)


sys.exit(main())
