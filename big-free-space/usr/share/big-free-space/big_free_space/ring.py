"""The disk as a ring: one arc per measured part, free space as the track,
and the free size in the middle."""

import math

from gi.repository import Adw, Gdk, Gtk

SIZE = 168
WIDTH = 20
# The parts in drawing order, clockwise from the top; style.css colors each.
PARTS = ("files", "cache", "trash", "system")


class UsageRing(Gtk.Overlay):
    def __init__(self, name: str) -> None:
        super().__init__(halign=Gtk.Align.CENTER)
        self.area = Gtk.DrawingArea(
            content_width=SIZE,
            content_height=SIZE,
            accessible_role=Gtk.AccessibleRole.IMG,
        )
        self.area.set_draw_func(self.draw)
        self.area.update_property([Gtk.AccessibleProperty.LABEL], [name])
        self.set_child(self.area)
        # Empty and unseen, they carry the colors style.css gives each part,
        # so the ring follows the theme and the accent color.
        self.swatches = {}
        for part in (*PARTS, "free"):
            swatch = Gtk.Box(
                css_classes=["ring-part", part],
                can_target=False,
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
            self.swatches[part] = swatch
            self.add_overlay(swatch)
        center = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            can_target=False,
        )
        self.free_label = Gtk.Label(css_classes=["title-1", "numeric"])
        self.total_label = Gtk.Label(css_classes=["dimmed"])
        center.append(self.free_label)
        center.append(self.total_label)
        self.add_overlay(center)
        self.total = 0
        self.parts: dict[str, float] = {}
        self.accent_handler = 0
        self.connect("realize", self.follow_accent)
        self.connect("unrealize", self.leave_accent)

    def follow_accent(self, *_args) -> None:
        self.accent_handler = Adw.StyleManager.get_default().connect(
            "notify::accent-color-rgba", lambda *_: self.area.queue_draw()
        )

    def leave_accent(self, *_args) -> None:
        Adw.StyleManager.get_default().disconnect(self.accent_handler)

    def set_usage(
        self,
        total: int,
        free: int,
        parts: dict[str, int],
        center: tuple[str, str],
        description: str,
    ) -> None:
        """Draws the parts, and the two lines of center in the middle. Parts
        larger together than the used space, as compressed files make them,
        are drawn shrunk to fit it."""
        self.total = total
        used = total - free
        whole = sum(parts.values())
        scale = used / whole if whole > used else 1
        self.parts = {part: size * scale for part, size in parts.items()}
        self.free_label.set_label(center[0])
        self.total_label.set_label(center[1])
        self.area.update_property([Gtk.AccessibleProperty.DESCRIPTION], [description])
        self.set_tooltip_text(description)
        self.area.queue_draw()

    def draw(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        radius = (min(width, height) - WIDTH) / 2
        cr.set_line_width(WIDTH)

        def arc(start: float, end: float, part: str) -> None:
            Gdk.cairo_set_source_rgba(cr, self.swatches[part].get_color())
            cr.arc(width / 2, height / 2, radius, start, end)
            cr.stroke()

        arc(0, 2 * math.pi, "free")
        if not self.total:
            return
        angle = -math.pi / 2
        for part in PARTS:
            sweep = 2 * math.pi * self.parts.get(part, 0) / self.total
            if sweep:
                arc(angle, angle + sweep, part)
                angle += sweep
