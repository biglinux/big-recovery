"""The list of restore points, newest first, each beside a line through time."""

import gettext
from collections.abc import Callable

from gi.repository import Adw, GLib, Gtk

from big_btrfs_snapshot.points import SpaceCount, day_title, detail, kind, local
from big_btrfs_snapshot.widgets import art, label

_ = gettext.gettext


class PointCard(Gtk.Box):
    """One restore point: its time, its kind, what it holds and the space it frees."""

    def __init__(self, point: dict, moment: GLib.DateTime, zone: GLib.TimeZone) -> None:
        super().__init__(
            spacing=14,
            css_classes=["point"],
            hexpand=True,
            margin_top=3,
            margin_bottom=3,
        )
        self.moment_text = f"{day_title(moment)}, {moment.format('%H:%M')}"
        kind_id, kind_name = kind(point)
        self.append(art(f"{kind_id}.svg", 40))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=3,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        head = Gtk.Box(spacing=10)
        head.append(label(moment.format("%H:%M"), "point-time", wrap=False))
        head.append(
            Gtk.Label(
                label=kind_name,
                css_classes=["point-kind", kind_id],
                valign=Gtk.Align.CENTER,
            )
        )
        texts.append(head)
        if text := detail(point, kind_id, zone):
            texts.append(label(text, "point-text"))
        chips = Gtk.Box(spacing=6, margin_top=4, visible=False)
        for holds, text, css in (
            (point["home"], _("With /home"), ["chip"]),
            (point["in_use"], _("In use until restart"), ["chip", "live"]),
        ):
            if holds:
                chips.append(Gtk.Label(label=text, css_classes=css))
                chips.set_visible(True)
        texts.append(chips)
        self.append(texts)
        self.size = label(
            "", "size", wrap=False, valign=Gtk.Align.CENTER, visible=False
        )
        self.size.set_tooltip_text(_("The space only this restore point takes"))
        self.append(self.size)
        self.waiting = Adw.Spinner(
            width_request=16,
            height_request=16,
            valign=Gtk.Align.CENTER,
            visible=False,
            tooltip_text=_("Counting the space…"),
        )
        self.waiting.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Counting the space…")]
        )
        self.append(self.waiting)

    def add_icon_button(
        self, icon: str, name: str, *classes: str, action: Callable[[], None]
    ) -> Gtk.Button:
        button = Gtk.Button(
            icon_name=icon,
            css_classes=["flat", "circular", *classes],
            valign=Gtk.Align.CENTER,
            tooltip_text=name,
        )
        button.update_property([Gtk.AccessibleProperty.LABEL], [name])
        button.connect("clicked", lambda *_: action())
        self.add_button(button)
        return button

    def add_button(self, button: Gtk.Button) -> None:
        """Every card has the same buttons, so a screen reader adds the moment."""
        button.update_property([Gtk.AccessibleProperty.DESCRIPTION], [self.moment_text])
        self.append(button)

    def show_space(self, frees: int | None, counting: bool, old: bool) -> None:
        """The space it frees, dimmed while that is old, or a spinner where it
        was never counted."""
        if frees is not None:
            self.size.set_label(GLib.format_size(frees))
        self.size.set_visible(frees is not None)
        self.waiting.set_visible(frees is None and counting)
        if old:
            self.size.add_css_class("stale")
        else:
            self.size.remove_css_class("stale")


class Timeline(Gtk.Box):
    """`restore`, `browse` and `remove` get the restore point and its moment;
    without the last two, the restore points can only be restored."""

    def __init__(
        self,
        points: list[dict],
        zone: GLib.TimeZone,
        restore: Callable[[dict, GLib.DateTime], None],
        browse: Callable[[dict], None] | None = None,
        remove: Callable[[dict, GLib.DateTime], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.cards: dict[str, PointCard] = {}
        heading = None
        for index, point in enumerate(reversed(points)):
            moment = local(point["created"], zone)
            title = day_title(moment)
            if title != heading:
                heading = title
                self.append(self.day_row(title, first=index == 0))
            card = PointCard(point, moment, zone)
            if browse:
                card.add_icon_button(
                    "folder-open-symbolic",
                    _("See files"),
                    action=lambda p=point: browse(p),
                )
            if remove:
                trash = card.add_icon_button(
                    "user-trash-symbolic",
                    _("Remove"),
                    "remove",
                    action=lambda p=point, m=moment: remove(p, m),
                )
                trash.set_sensitive(not point["in_use"])
            button = Gtk.Button(
                label=_("Restore"), css_classes=["restore"], valign=Gtk.Align.CENTER
            )
            button.connect("clicked", lambda *_, p=point, m=moment: restore(p, m))
            card.add_button(button)
            self.cards[point["name"]] = card
            row = Gtk.Box(spacing=12)
            row.append(
                self.rail(
                    kind(point)[0], first=index == 0, last=index == len(points) - 1
                )
            )
            row.append(card)
            self.append(row)

    def day_row(self, title: str, first: bool) -> Gtk.Widget:
        row = Gtk.Box(spacing=12)
        # Not expanding: the heading takes the width, the rail keeps 24 px,
        # and the window's spare height stays below the list.
        line = Gtk.Box(width_request=24, hexpand=False, vexpand=False)
        if not first:
            line.append(
                Gtk.Box(
                    css_classes=["rail-line"],
                    vexpand=True,
                    hexpand=True,
                    halign=Gtk.Align.CENTER,
                )
            )
        row.append(line)
        row.append(label(title, "day", margin_top=8, margin_bottom=4, hexpand=True))
        return row

    def rail(self, kind_id: str, first: bool, last: bool) -> Gtk.Widget:
        def line(end: bool) -> Gtk.Widget:
            return Gtk.Box(
                css_classes=[] if end else ["rail-line"],
                vexpand=True,
                halign=Gtk.Align.CENTER,
            )

        # Both segments expand, so the node stays level with the card's middle;
        # the rail itself does not, or the rows would share the spare height.
        rail = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, width_request=24, vexpand=False
        )
        rail.append(line(first))
        rail.append(
            Gtk.Box(css_classes=["rail-node", kind_id], halign=Gtk.Align.CENTER)
        )
        rail.append(line(last))
        return rail

    def show_space(self, space: SpaceCount, counting: bool) -> None:
        """In place, since rebuilding the list would drop a click on its way."""
        for name, card in self.cards.items():
            card.show_space(
                space.frees.get(name), counting, counting or space.together is None
            )
