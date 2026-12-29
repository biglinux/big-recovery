"""From a live system: the systems installed on the computer's disks, to choose
the one to restore."""

import gettext
from collections.abc import Callable

from gi.repository import Adw, GLib, Gtk

from big_btrfs_snapshot.points import local, when
from big_btrfs_snapshot.widgets import art, label

_ = gettext.gettext
ngettext = gettext.ngettext


def system_name(system: dict) -> str:
    return system["hostname"] or system["name"] or system["device"]


def disk_text(system: dict) -> str:
    return (
        # TRANSLATORS: "BigLinux, on the KIOXIA disk (220.6 GB)".
        _("%(system)s, on the %(disk)s disk (%(size)s)")
        % {
            "system": system["name"] or _("Linux"),
            "disk": system["disk"] or system["device"],
            "size": GLib.format_size(system["size"]),
        }
    )


def system_zone(system: dict) -> GLib.TimeZone:
    """The installed system's own time zone, else this one's."""
    if system["timezone"]:
        try:
            return GLib.TimeZone.new_identifier(system["timezone"])
        except TypeError:
            pass  # GLib knows no zone of that name: this system's stands in
    return GLib.TimeZone.new_local()


def systems_page(systems: list[dict], chosen: Callable[[dict], None]) -> Gtk.Widget:
    column = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=14,
        margin_top=28,
        margin_bottom=28,
        margin_start=24,
        margin_end=24,
    )
    column.append(
        label(
            _("Which installed system do you want to restore?"),
            "hero-title",
            xalign=0.5,
            justify=Gtk.Justification.CENTER,
        )
    )
    column.append(
        label(
            _(
                "The computer started from the USB drive, in live mode. Choose "
                "the system installed on the computer that should go back to an "
                "earlier moment."
            ),
            "help-lead",
            xalign=0.5,
            justify=Gtk.Justification.CENTER,
            margin_bottom=8,
        )
    )
    for system in systems:
        column.append(system_card(system, chosen))
    return Gtk.ScrolledWindow(
        hscrollbar_policy=Gtk.PolicyType.NEVER,
        child=Adw.Clamp(maximum_size=680, child=column),
    )


def system_card(system: dict, chosen: Callable[[dict], None]) -> Gtk.Widget:
    """One installed system, in words a person recognizes: the computer's
    name, the disk it is on and its newest restore point."""
    count = len(system["points"])
    newest = local(
        max(point["created"] for point in system["points"]), system_zone(system)
    )
    texts = (
        (system_name(system), "system-name"),
        (disk_text(system), "system-text"),
        (
            # TRANSLATORS: "10 restore points · newest today, 16:00".
            _("%(count)s · newest %(when)s")
            % {
                "count": ngettext("%d restore point", "%d restore points", count)
                % count,
                "when": when(newest),
            },
            "system-text",
        ),
    )
    lines = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=4,
        hexpand=True,
        valign=Gtk.Align.CENTER,
    )
    for text, css in texts:
        lines.append(label(text, css))
    card = Gtk.Box(spacing=18)
    card.append(art("hero.svg", 64))
    card.append(lines)
    card.append(
        Gtk.Image(
            icon_name="go-next-symbolic",
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
        )
    )
    button = Gtk.Button(child=card, css_classes=["system-card"])
    button.update_property(
        [Gtk.AccessibleProperty.LABEL], [" ".join(text for text, _css in texts)]
    )
    button.connect("clicked", lambda *_: chosen(system))
    return button
