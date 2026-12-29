"""What the three windows show alike."""

from __future__ import annotations

import gettext
from functools import partial
from pathlib import Path

from gi.repository import Adw, Gdk, GObject, Gtk

from big_recovery_kit import commands

# This module's words are in big-recovery's catalog, whichever program shows them.
_ = partial(gettext.dgettext, "big-recovery")


def load_style(path: Path) -> None:
    provider = Gtk.CssProvider()
    provider.load_from_path(str(path))
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def page(
    title: str, content: Gtk.Widget, window_buttons: bool = True
) -> Adw.NavigationPage:
    """A page over another, with a labeled way back while it can be left."""
    header = Adw.HeaderBar(
        show_back_button=False,
        show_start_title_buttons=window_buttons,
        show_end_title_buttons=window_buttons,
    )
    back = Gtk.Button(
        child=Adw.ButtonContent(icon_name="go-previous-symbolic", label=_("Back")),
        action_name="navigation.pop",
    )
    header.pack_start(back)
    view = Adw.ToolbarView(content=content)
    view.add_top_bar(header)
    result = Adw.NavigationPage(title=title, child=view)
    result.bind_property("can-pop", back, "visible", GObject.BindingFlags.SYNC_CREATE)
    return result


def show_failure(parent: Gtk.Widget, message: str) -> None:
    dialog = Adw.AlertDialog(heading=_("It did not work"), body=message)
    dialog.add_response("close", _("Close"))
    dialog.present(parent)


def show_about(parent: Gtk.Widget, name: str, icon: str, comments: str) -> None:
    dialog = Adw.AboutDialog(
        application_name=name,
        application_icon=icon,
        developer_name="BigLinux",
        website="https://www.biglinux.com.br",
        issue_url="https://github.com/biglinux/big-recovery/issues",
        license_type=Gtk.License.GPL_3_0,
        comments=comments,
    )

    # The package's version is its build date; a checkout has none to show.
    def answered(result: commands.Result) -> None:
        if result.ok:
            dialog.set_version(result.out.split()[-1])

    commands.run(["pacman", "-Q", "big-recovery"], answered)
    dialog.present(parent)
