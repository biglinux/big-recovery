"""Widgets the pages of the recovery screen are made of."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gtk

from big_recovery_kit import interface

ART = Path(__file__).parent.parent / "art"


def label(
    text: str, *classes: str, wrap: bool = True, chars: int | None = None, **props
) -> Gtk.Label:
    widget = Gtk.Label(
        label=text, xalign=0, wrap=wrap, css_classes=list(classes), **props
    )
    if chars:
        widget.set_max_width_chars(chars)
    return widget


def pairs(widgets: list[Gtk.Widget]) -> tuple[Gtk.Box, list[Gtk.Box]]:
    """Four widgets in one row of equal columns, built as two pairs so a
    breakpoint can stack the pairs (2x2) or everything (one column)."""
    outer = Gtk.Box(spacing=16, homogeneous=True)
    inners = []
    for first, second in (widgets[:2], widgets[2:]):
        inner = Gtk.Box(spacing=16, homogeneous=True)
        inner.append(first)
        inner.append(second)
        outer.append(inner)
        inners.append(inner)
    return outer, inners


def stacking(
    medium: list[Gtk.Box], narrow: list[Gtk.Box]
) -> tuple[Adw.Breakpoint, Adw.Breakpoint]:
    """Breakpoints that turn the rows of `medium` into columns on a medium
    screen, and those of both on a narrow one."""
    conditions = ("max-width: 1000sp", "max-width: 720sp")
    breakpoints = tuple(
        Adw.Breakpoint.new(Adw.BreakpointCondition.parse(text)) for text in conditions
    )
    for breakpoint, rows in zip(breakpoints, (medium, medium + narrow), strict=True):
        for row in rows:
            breakpoint.add_setter(row, "orientation", Gtk.Orientation.VERTICAL)
    return breakpoints


def adaptive(
    child: Gtk.Widget, breakpoints: tuple[Adw.Breakpoint, ...]
) -> Adw.BreakpointBin:
    """The person may be here because the screen is too small or too big."""
    content = Adw.BreakpointBin(child=child, width_request=360, height_request=300)
    for breakpoint in breakpoints:
        content.add_breakpoint(breakpoint)
    return content


def art_card(art: str, title: str, text: str, run: Callable[[], None]) -> Gtk.Button:
    """A large card with an illustration of the situation it is for; the
    longer text is its tooltip and accessible description."""
    button = Gtk.Button(
        css_classes=["art-card"],
        overflow=Gtk.Overflow.HIDDEN,
        hexpand=True,
        tooltip_text=text,
    )
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    field = Gtk.Box(css_classes=["art-field"], height_request=136)
    image = Gtk.Image.new_from_file(str(ART / f"{art}.svg"))
    image.set_pixel_size(128)
    image.set_hexpand(True)
    image.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
    field.append(image)
    box.append(field)
    box.append(
        label(
            title,
            "art-title",
            margin_top=12,
            margin_bottom=14,
            margin_start=16,
            margin_end=16,
        )
    )
    button.set_child(box)
    button.update_property([Gtk.AccessibleProperty.LABEL], [title])
    button.update_property([Gtk.AccessibleProperty.DESCRIPTION], [text])
    button.connect("clicked", lambda *_: run())
    return button


def chip(icon: str, color: str) -> Gtk.Box:
    box = Gtk.Box(
        css_classes=["chip", color], halign=Gtk.Align.START, valign=Gtk.Align.CENTER
    )
    box.set_size_request(40, 40)
    box.append(
        Gtk.Image(
            icon_name=icon,
            pixel_size=20,
            hexpand=True,
            valign=Gtk.Align.CENTER,
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
        )
    )
    return box


def page(
    title: str, *children: Gtk.Widget, breakpoints: tuple[Adw.Breakpoint, ...] = ()
) -> Adw.NavigationPage:
    column = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=16,
        margin_top=12,
        margin_bottom=24,
        margin_start=32,
        margin_end=32,
    )
    for child in children:
        column.append(child)
    scroller = Gtk.ScrolledWindow(
        hscrollbar_policy=Gtk.PolicyType.NEVER,
        vexpand=True,
        child=Adw.Clamp(maximum_size=1120, child=column),
    )
    content = adaptive(scroller, breakpoints) if breakpoints else scroller
    return interface.page(title, content, window_buttons=False)


def choice(
    title: str,
    consequence: str,
    button_label: str | None,
    on_click: Callable[[], None] | None,
    primary: bool = False,
) -> Gtk.Box:
    """One way to fix: what it is, what it does to the computer, and its
    button; without one, the card only informs."""
    box = Gtk.Box(spacing=16, css_classes=["tile", "choice"])
    if primary:
        box.add_css_class("current")
    text = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=4,
        hexpand=True,
        valign=Gtk.Align.CENTER,
    )
    text.append(label(title, "tile-title"))
    text.append(label(consequence, "tile-text"))
    box.append(text)
    if button_label is None or on_click is None:
        return box
    button = named_button(
        button_label, f"{button_label}: {title}", "primary" if primary else "ghost"
    )
    button.set_valign(Gtk.Align.CENTER)
    button.update_property([Gtk.AccessibleProperty.DESCRIPTION], [consequence])
    button.connect("clicked", lambda *_: on_click())
    box.append(button)
    return box


def named_button(text: str, name: str, *classes: str) -> Gtk.Button:
    """A button showing a short text whose accessible name says what it acts
    on. GTK names a button after its label property even over an accessible
    label, so the text goes in a child label."""
    button = Gtk.Button(child=Gtk.Label(label=text), css_classes=list(classes))
    button.update_property([Gtk.AccessibleProperty.LABEL], [name])
    return button


def on_keys(widget: Gtk.Widget, keys: str, run: Callable[[], None]) -> None:
    """Runs on these keys wherever the focus is in the widget's window."""

    def pressed(*_args: object) -> bool:
        run()
        return True

    controller = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)
    controller.add_shortcut(
        Gtk.Shortcut(
            trigger=Gtk.ShortcutTrigger.parse_string(keys),
            action=Gtk.CallbackAction.new(pressed),
        )
    )
    widget.add_controller(controller)
