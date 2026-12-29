"""The bar at the bottom of the recovery screen: the way home, the programs
opened from it, the connection, and the ways out."""

from __future__ import annotations

import gettext
from collections.abc import Callable
from typing import NamedTuple

from gi.repository import Gio, Gtk
from gi.repository import Gtk4LayerShell as LayerShell

from big_recovery import desktop, kwin

_ = gettext.gettext


class Exit(NamedTuple):
    """A way out of the recovery screen."""

    icon: str
    text: str
    run: Callable[[], None]


def on_keys(widget: Gtk.Widget, keys: str, run: Callable[..., bool]) -> None:
    """Runs on these keys wherever the focus is in the widget's window."""
    controller = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)
    controller.add_shortcut(
        Gtk.Shortcut(
            trigger=Gtk.ShortcutTrigger.parse_string(keys),
            action=Gtk.CallbackAction.new(run),
        )
    )
    widget.add_controller(controller)


class Panel(Gtk.Box):
    """The bar, in a window of its own that keeps maximized windows above it.
    Mutter offers no such windows: `strip` is None there, and the bar belongs
    at the bottom of `main`, the recovery window."""

    def __init__(
        self,
        main: Gtk.Window,
        go_home: Callable[[], None],
        open_network: Callable[[], None],
        exits: tuple[Exit, ...],
    ) -> None:
        super().__init__(spacing=6, css_classes=["panel"])
        self.main = main
        # What a narrow screen hides: there the ways out show only their icons.
        self.exit_labels: list[Gtk.Label] = []
        # BigLinux's logo; distributions built on it without that icon get a home.
        logo = Gtk.Image(
            gicon=Gio.ThemedIcon.new_from_names(["big-logo", "go-home-symbolic"]),
            pixel_size=20,
        )
        self.append(self.button(logo, Gtk.Label(label=_("Recovery")), go_home, "home"))
        # Programs opened from this screen, to bring them back to the front.
        self.running = Gtk.Box(spacing=6)
        self.running_buttons: dict[int, Gtk.Button] = {}
        self.append(self.running)
        self.append(Gtk.Box(hexpand=True))
        self.network_icon = Gtk.Image()
        self.network_label = Gtk.Label()
        self.append(self.button(self.network_icon, self.network_label, open_network))
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        for icon, text, run in exits:
            name = Gtk.Label(label=text)
            self.exit_labels.append(name)
            button = self.button(Gtk.Image(icon_name=icon), name, run)
            button.set_tooltip_text(text)
            button.update_property([Gtk.AccessibleProperty.LABEL], [text])
            self.append(button)
        self.strip = self.strip_window() if LayerShell.is_supported() else None

    def button(
        self,
        icon: Gtk.Image,
        text: Gtk.Label,
        run: Callable[[], None],
        *classes: str,
    ) -> Gtk.Button:
        box = Gtk.Box(spacing=8)
        box.append(icon)
        box.append(text)
        button = Gtk.Button(child=box, css_classes=["flat", *classes])

        def clicked(*_args: object) -> None:
            # Its dialogs open on the main window, which needs the keyboard back.
            self.leave()
            run()

        button.connect("clicked", clicked)
        return button

    def strip_window(self) -> Gtk.Window:
        """A window along the bottom edge that other windows leave free. F6
        moves the keyboard to it and back, as on the desktop's own panel."""
        strip = Gtk.Window(
            application=self.main.get_application(), title=_("Recovery panel")
        )
        strip.set_child(self)
        LayerShell.init_for_window(strip)
        LayerShell.set_namespace(strip, "big-recovery-panel")
        LayerShell.set_layer(strip, LayerShell.Layer.TOP)
        for edge in (
            LayerShell.Edge.BOTTOM,
            LayerShell.Edge.LEFT,
            LayerShell.Edge.RIGHT,
        ):
            LayerShell.set_anchor(strip, edge, True)
        LayerShell.auto_exclusive_zone_enable(strip)
        LayerShell.set_keyboard_mode(strip, LayerShell.KeyboardMode.ON_DEMAND)
        on_keys(self.main, "F6", self.enter)
        on_keys(strip, "F6|Escape", self.leave)
        strip.present()
        return strip

    def enter(self, *_args: object) -> bool:
        """Takes the keyboard until the person leaves the bar."""
        # KWin and big-compositor read a panel's keyboard mode when it maps, so
        # the panel maps again.
        LayerShell.set_keyboard_mode(self.strip, LayerShell.KeyboardMode.EXCLUSIVE)
        self.strip.set_visible(False)
        self.strip.set_visible(True)
        self.child_focus(Gtk.DirectionType.TAB_FORWARD)
        return True

    def leave(self, *_args: object) -> bool:
        """Gives the keyboard back to the main window and brings it up."""
        if self.strip is not None:
            # The token is asked for while the panel still holds the keyboard,
            # so the compositor hands the keyboard to the window.
            context = self.strip.get_display().get_app_launch_context()
            self.main.set_startup_id(context.get_startup_notify_id(None, []))
            LayerShell.set_keyboard_mode(self.strip, LayerShell.KeyboardMode.ON_DEMAND)
            self.main.present()
        return True

    def close(self) -> None:
        """The session ends with the application's last window."""
        if self.strip is not None:
            self.strip.destroy()

    def program_started(self, pid: int, argv: tuple[str, ...]) -> None:
        # Only KWin raises windows for us, and KWin always gives the strip.
        if not kwin.running():
            return
        name = argv[0].rsplit("/", 1)[-1]
        image = Gtk.Image(icon_name="application-x-executable-symbolic")
        if info := desktop.app_info(argv):
            name = info.get_name()
            if icon := info.get_icon():
                image.set_from_gicon(icon)
        box = Gtk.Box(spacing=8)
        box.append(image)
        box.append(Gtk.Label(label=name))
        button = Gtk.Button(
            child=box, css_classes=["flat", "running"], tooltip_text=name
        )

        def clicked(*_args: object) -> None:
            LayerShell.set_keyboard_mode(self.strip, LayerShell.KeyboardMode.ON_DEMAND)
            kwin.raise_window(pid)

        button.connect("clicked", clicked)
        self.running_buttons[pid] = button
        self.running.append(button)

    def program_ended(self, pid: int) -> None:
        if button := self.running_buttons.pop(pid, None):
            self.running.remove(button)

    def show_connection(self, kind: str) -> None:
        """The connection, by NetworkManager's name for its type; empty for none."""
        icon, text = {
            "802-3-ethernet": ("network-wired-symbolic", _("Internet by cable")),
            "802-11-wireless": ("network-wireless-symbolic", _("Wi-Fi")),
            "": ("network-offline-symbolic", _("No internet")),
        }.get(kind, ("network-transmit-receive-symbolic", _("Connected")))
        self.network_icon.set_from_icon_name(icon)
        self.network_label.set_label(text)
