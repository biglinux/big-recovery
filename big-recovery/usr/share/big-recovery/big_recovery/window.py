"""The recovery screen: what was found, in order, and one page per fix."""

from __future__ import annotations

import gettext
import shutil
import threading
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk
from gi.repository import Gtk4LayerShell as LayerShell

from big_recovery import actions, checks, desktop, wifi_agent, windows

_ = gettext.gettext
ngettext = gettext.ngettext

STYLE = Path(__file__).with_name("style.css")
FORUM = "https://forum.biglinux.com.br"
QR_BYTES = 600

ART = Path(__file__).parent.parent / "art"
# The checks in the order their fixes come: an update needs room and a
# connection; the video driver comes last.
FIX_ORDER = ("disk", "network", "update", "video")
Step = Callable[[Callable[[bool], None], Callable[[str], None]], None]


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


def option_tile(
    icon: str, color: str, title: str, text: str, on_click: Callable[[], None]
) -> Gtk.Button:
    button = Gtk.Button(css_classes=["tile"], hexpand=True)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.append(chip(icon, color))
    box.append(label(title, "tile-title"))
    box.append(label(text, "tile-text", chars=24))
    button.set_child(box)
    button.update_property(
        [Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION],
        [title, text],
    )
    button.connect("clicked", lambda *_: on_click())
    return button


def tile_grid(tiles: list[Gtk.Widget], columns: int = 4) -> Gtk.Grid:
    grid = Gtk.Grid(column_spacing=16, row_spacing=16, column_homogeneous=True)
    for index, tile in enumerate(tiles):
        grid.attach(tile, index % columns, index // columns, 1, 1)
    return grid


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
    view = Adw.ToolbarView(content=scroller)
    header = Adw.HeaderBar(
        show_end_title_buttons=False,
        show_start_title_buttons=False,
        show_back_button=False,
    )
    back = Gtk.Button(
        child=Adw.ButtonContent(icon_name="go-previous-symbolic", label=_("Back")),
        action_name="navigation.pop",
    )
    header.pack_start(back)
    view.add_top_bar(header)
    if breakpoints:
        adaptive = Adw.BreakpointBin(child=view, width_request=360, height_request=300)
        for breakpoint in breakpoints:
            adaptive.add_breakpoint(breakpoint)
        result = Adw.NavigationPage(title=title, child=adaptive)
    else:
        result = Adw.NavigationPage(title=title, child=view)
    result.bind_property("can-pop", back, "visible", GObject.BindingFlags.SYNC_CREATE)
    return result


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


def qr_code(text: str) -> Gtk.Widget | None:
    """The start of the summary as a QR code for a phone camera, drawn from
    its module matrix; None without python-qrcode. The whole summary is
    shown and saved below it: past QR_BYTES a phone camera reads the squares
    poorly from a screen."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_L)
    code.add_data(text.encode("utf-8")[:QR_BYTES])
    code.make(fit=True)
    matrix = code.get_matrix()
    module = 4

    def draw(_area: Gtk.DrawingArea, cr, _width: int, _height: int) -> None:
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.set_source_rgb(0, 0, 0)
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    cr.rectangle(x * module, y * module, module, module)
        cr.fill()

    side = len(matrix) * module
    area = Gtk.DrawingArea(
        content_width=side,
        content_height=side,
        halign=Gtk.Align.START,
        valign=Gtk.Align.START,
        accessible_role=Gtk.AccessibleRole.IMG,
    )
    area.set_draw_func(draw)
    area.update_property(
        [Gtk.AccessibleProperty.LABEL],
        [_("Square code with the summary, for a phone camera")],
    )
    return area


class RecoveryWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(
            application=app,
            title=_("System Recovery"),
            width_request=360,
            height_request=360,
        )
        provider = Gtk.CssProvider()
        provider.load_from_path(str(STYLE))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.desktop = desktop.last_desktop()
        self.findings: list[checks.Finding] = []
        self.nav = Adw.NavigationView()
        self.toasts = Adw.ToastOverlay(child=self.nav, vexpand=True)
        self.network_label = Gtk.Label()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["page"])
        root.append(self.toasts)
        self.busy = False
        self.dock_box = self.dock()
        # A panel of its own keeps maximized windows above it; Mutter offers
        # no such panels, and there the dock stays at the bottom of the window.
        self.panel = self.panel_window(app) if LayerShell.is_supported() else None
        if self.panel is None:
            root.append(self.dock_box)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 700sp"))
        for text in self.session_labels:
            narrow.add_setter(text, "visible", False)
        self.add_breakpoint(narrow)
        self.set_content(root)
        self.connect("close-request", self.on_close_request)
        self.refresh()
        # The home page and the dock show the connection, so they follow
        # NetworkManager: the person may connect from the network window.
        self.network_changed = False
        self.nav.connect("popped", lambda *_: self.refresh_if_home())
        # GIO keeps the shared connection only while someone holds it; losing
        # it would close the connection and drop the subscription.
        self.system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.system_bus.signal_subscribe(
            "org.freedesktop.NetworkManager",
            "org.freedesktop.NetworkManager",
            "StateChanged",
            "/org/freedesktop/NetworkManager",
            None,
            Gio.DBusSignalFlags.NONE,
            self.on_network_state,
        )
        self.wifi_agent_watch = wifi_agent.register(self.system_bus, self)

    # Home ------------------------------------------------------------------

    def refresh(self) -> None:
        """Run the checks again and show the home page with what they found."""
        self.home = self.home_page()
        self.nav.replace([self.home])
        self.run_checks()

    def on_network_state(
        self,
        _bus: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _interface: str,
        _signal: str,
        parameters: GLib.Variant,
    ) -> None:
        self.update_network_icon()
        self.network_changed = True
        self.refresh_if_home()

    def refresh_if_home(self) -> None:
        if (
            self.network_changed
            and not self.busy
            and self.nav.get_visible_page() is self.home
        ):
            self.network_changed = False
            self.refresh()

    def home_page(self) -> Adw.NavigationPage:
        """The checks as cards that fill in as each one finishes, the four
        ways to look for help, and the tools; everything usable at once."""
        self.findings = []
        self.check_cards: dict[str, Gtk.Box] = {}
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            margin_top=24,
            margin_bottom=24,
            margin_start=56,
            margin_end=56,
            valign=Gtk.Align.CENTER,
        )
        self.home_title = label(_("Checking the computer…"), "home-title")
        self.home_subtitle = label("", "home-subtitle")
        self.home_subtitle.set_visible(False)
        column.append(self.home_title)
        column.append(self.home_subtitle)
        checks_row = []
        for kind, icon, name in (
            ("disk", "drive-harddisk-symbolic", _("Disk space")),
            ("update", "software-update-available-symbolic", _("Update")),
            ("network", "network-wired-symbolic", _("Internet")),
            ("video", "video-display-symbolic", _("Video card")),
        ):
            card = self.check_card(kind, icon, name)
            self.check_cards[kind] = card
            checks_row.append(card)
        checks_outer, checks_inners = pairs(checks_row)
        checks_outer.set_margin_top(12)
        column.append(checks_outer)
        self.cards_heading = label(_("What is happening?"), "home-heading")
        self.cards_heading.set_margin_top(28)
        self.cards_heading.set_margin_bottom(12)
        column.append(self.cards_heading)
        art_cards = []
        for art, title, text, run in (
            (
                "screen",
                _("Screen problem"),
                _("Black, too big or too small, rotated or zoomed in."),
                lambda: self.nav.push(self.screen_page()),
            ),
            (
                "desktop",
                _("Desktop problem"),
                _("It freezes, or the panel and the icons are gone or out of place."),
                lambda: self.nav.push(self.desktop_page()),
            ),
            (
                "restore",
                _("Go back to an earlier day"),
                _("Undoes changes made to the system after that day."),
                lambda: self.nav.push(self.restore_page()),
            ),
            (
                "help",
                _("Ask for help"),
                _("Forum and Telegram, from your phone."),
                lambda: self.nav.push(self.help_page()),
            ),
        ):
            art_cards.append(art_card(art, title, text, run))
        cards_outer, cards_inners = pairs(art_cards)
        column.append(cards_outer)
        tools = label(_("Tools"), "home-tools", wrap=False)
        tools.set_margin_top(28)
        tools.set_margin_bottom(6)
        column.append(tools)
        tools_box, tool_rows = self.tools()
        column.append(tools_box)
        scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=Adw.Clamp(maximum_size=1280, tightening_threshold=1280, child=column),
        )
        # The person may be here because the screen is too small or too big.
        adaptive = Adw.BreakpointBin(
            child=scroller, width_request=360, height_request=300
        )
        medium = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 1000sp"))
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
        for outer in (checks_outer, cards_outer):
            medium.add_setter(outer, "orientation", Gtk.Orientation.VERTICAL)
            narrow.add_setter(outer, "orientation", Gtk.Orientation.VERTICAL)
        for box in (*checks_inners, *cards_inners, *tool_rows):
            narrow.add_setter(box, "orientation", Gtk.Orientation.VERTICAL)
        for side in ("margin-start", "margin-end"):
            narrow.add_setter(column, side, 20)
        adaptive.add_breakpoint(medium)
        adaptive.add_breakpoint(narrow)
        return Adw.NavigationPage(
            title=_("System Recovery"), child=adaptive, tag="home"
        )

    def check_card(self, kind: str, icon: str, name: str) -> Gtk.Box:
        card = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["check"]
        )
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Image(icon_name=icon, css_classes=["check-kind"]))
        top.append(label(name, "check-name", wrap=False))
        top.append(Gtk.Box(hexpand=True))
        top.append(Adw.Spinner(width_request=16, height_request=16))
        card.append(top)
        card.append(label(_("Checking…"), "check-result"))
        return card

    def run_checks(self) -> None:
        """Each check on its own thread; the cards fill in as they finish and
        the findings stay in fix order."""
        measures = {
            "disk": lambda: (checks.disk(), shutil.disk_usage("/")),
            "update": lambda: (checks.update(), None),
            "network": lambda: (checks.network(), checks.connection_type()),
            "video": lambda: (checks.video(), checks.video_driver()),
        }
        self.pending_checks = len(measures)
        home = self.home
        for kind, measure in measures.items():
            threading.Thread(
                target=lambda k=kind, m=measure: GLib.idle_add(
                    self.check_done, home, k, *m()
                ),
                daemon=True,
            ).start()

    def check_done(
        self, home: Adw.NavigationPage, kind: str, finding: checks.Finding | None, fact
    ) -> None:
        if home is not self.home:
            return  # the home page was rebuilt since this check started
        if finding:
            self.findings.append(finding)
            self.findings.sort(key=lambda f: FIX_ORDER.index(f.kind))
        self.pending_checks -= 1
        self.fill_check(kind, finding, fact)
        # Problem numbers and what waits for what change with each finding.
        for other in FIX_ORDER:
            if other != kind and self.has(other):
                self.fill_check(
                    other, next(f for f in self.findings if f.kind == other), None
                )
        if self.pending_checks == 0:
            count = len(self.findings)
            if count:
                self.home_title.set_label(
                    ngettext("%d problem found", "%d problems found", count) % count
                )
                if self.has("disk") and self.has("update"):
                    self.home_subtitle.set_label(
                        _(
                            "Fix them in the order of the numbers: without free space, the update cannot finish."
                        )
                    )
                    self.home_subtitle.set_visible(True)
                self.cards_heading.set_label(_("Is something else happening?"))
            else:
                self.home_title.set_label(_("The check found no problems."))

    def fill_check(self, kind: str, finding: checks.Finding | None, fact) -> None:
        card = self.check_cards[kind]
        top, result = card.get_first_child(), card.get_first_child().get_next_sibling()
        while result.get_next_sibling():
            card.remove(result.get_next_sibling())
        top.remove(top.get_last_child())
        if finding is None:
            card.remove_css_class("found")
            top.append(
                Gtk.Image(icon_name="emblem-ok-symbolic", css_classes=["check-ok"])
            )
            result.set_label(self.check_fact(kind, fact))
            return
        card.add_css_class("found")
        number = self.findings.index(finding) + 1
        top.append(Gtk.Label(label=str(number), css_classes=["check-number"]))
        text, action_text, run = self.check_problem(finding, fact)
        result.set_label(text)
        action = named_button(action_text, f"{action_text}: {text}", "primary")
        action.set_halign(Gtk.Align.START)
        action.connect("clicked", lambda *_: run())
        # An update needs room and a connection: it waits for them.
        if finding.kind == "update" and (self.has("disk") or self.has("network")):
            action.set_sensitive(False)
            result.set_label(
                text
                + "\n"
                + (
                    _("Free space before continuing.")
                    if self.has("disk")
                    else _("Connect to the internet first.")
                )
            )
        card.append(action)

    def check_fact(self, kind: str, fact) -> str:
        if kind == "disk" and fact is not None:
            return _("%(free)s free of %(total)s") % {
                "free": GLib.format_size(fact.free),
                "total": GLib.format_size(fact.total),
            }
        if kind == "update":
            return _("The last one finished")
        if kind == "network":
            return {
                "802-3-ethernet": _("Connected by cable"),
                "802-11-wireless": _("Connected to Wi-Fi"),
            }.get(fact, _("Connected"))
        if kind == "video" and fact:
            return _("Driver in use: %s") % fact
        return _("No problem seen")

    def check_problem(
        self, finding: checks.Finding, fact
    ) -> tuple[str, str, Callable[[], None]]:
        detail = finding.detail
        if finding.kind == "disk":
            return (
                _("Only %(free)s free of %(total)s")
                % {
                    "free": GLib.format_size(detail["free"]),
                    "total": GLib.format_size(detail["total"]),
                },
                _("Free space"),
                lambda: self.nav.push(self.disk_page()),
            )
        if finding.kind == "network":
            return _("No connection"), _("Connect"), self.open_network
        if finding.kind == "update":
            started = detail.get("started")
            text = (
                _("Stopped halfway on %s") % started.to_local().format("%x %H:%M")
                if detail["interrupted"] and started
                else _("Stopped halfway")
            )
            return (
                text,
                _("Continue the update"),
                lambda: self.nav.push(self.update_page()),
            )
        if detail["safe_video"]:
            text = _("Drawn without the video card driver (safe mode)")
        else:
            text = _("The video card driver did not start")
        return text, _("See options"), lambda: self.nav.push(self.video_page())

    def tools(self) -> tuple[Gtk.Box, list[Gtk.Box]]:
        """The tools in two rows of three; the rows, which a breakpoint can
        stack into one column."""
        d = self.desktop
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        rows = [Gtk.Box(spacing=16, homogeneous=True) for _row in range(2)]
        for row in rows:
            box.append(row)
        for index, (icon, title, text, run) in enumerate(
            (
                (
                    "folder-symbolic",
                    _("My files"),
                    _("Copy, view or delete files."),
                    self.open_files,
                ),
                (
                    "system-software-install-symbolic",
                    _("Programs"),
                    _("Install or remove programs."),
                    lambda: self.launch(
                        (("pamac-manager",),), _("Pamac is not installed.")
                    ),
                ),
                (
                    "video-display-symbolic",
                    _("Drivers"),
                    _("Video, Wi-Fi and printer."),
                    lambda: self.launch(
                        (("big-driver-manager",),),
                        _("The Driver Manager is not installed."),
                    ),
                ),
                (
                    "computer-symbolic",
                    _("Computer information"),
                    _("To show whoever is helping."),
                    lambda: self.launch(
                        (("big-hardware-info",),),
                        _("Big Hardware Info is not installed."),
                    ),
                ),
                (
                    "emblem-system-symbolic",
                    _("Control Center"),
                    _("All the settings."),
                    lambda: self.launch(
                        (("bigcontrolcenter",),) + desktop.tools(d, "settings"),
                        _("No settings program is installed."),
                    ),
                ),
                (
                    "utilities-terminal-symbolic",
                    _("Terminal"),
                    _("For those who use commands."),
                    lambda: self.launch(
                        desktop.tools(d, "terminal"), _("No terminal is installed.")
                    ),
                ),
            )
        ):
            button = Gtk.Button(css_classes=["flat", "tool"], tooltip_text=text)
            content = Gtk.Box(spacing=12)
            content.append(Gtk.Image(icon_name=icon, css_classes=["tool-icon"]))
            content.append(label(title, "tool-title"))
            button.set_child(content)
            button.update_property([Gtk.AccessibleProperty.LABEL], [title])
            button.update_property([Gtk.AccessibleProperty.DESCRIPTION], [text])
            button.connect("clicked", lambda *_, r=run: r())
            rows[index // 3].append(button)
        return box, rows

    def has(self, kind: str) -> bool:
        return any(f.kind == kind for f in self.findings)

    def dock(self) -> Gtk.Box:
        dock = Gtk.Box(spacing=6, css_classes=["panel"])
        self.session_labels: list[Gtk.Label] = []

        def button(
            icon: Gtk.Widget,
            text: str | Gtk.Label,
            on_click: Callable[[], None],
            *classes,
        ) -> Gtk.Button:
            box = Gtk.Box(spacing=8)
            box.append(icon)
            box.append(text if isinstance(text, Gtk.Label) else Gtk.Label(label=text))
            widget = Gtk.Button(child=box, css_classes=["flat", *classes])

            def clicked(*_args) -> None:
                # Its dialogs open on the window, which needs the keyboard back.
                self.leave_panel()
                on_click()

            widget.connect("clicked", clicked)
            return widget

        def session_button(
            icon_name: str, text: str, on_click: Callable[[], None]
        ) -> Gtk.Button:
            """Named and with a tooltip, since a narrow screen shows the icon only."""
            name = Gtk.Label(label=text)
            self.session_labels.append(name)
            widget = button(Gtk.Image(icon_name=icon_name), name, on_click)
            widget.set_tooltip_text(text)
            widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
            return widget

        # BigLinux's logo; distributions built on it without that icon get a home.
        logo = Gtk.Image(
            gicon=Gio.ThemedIcon.new_from_names(["big-logo", "go-home-symbolic"]),
            pixel_size=20,
        )
        dock.append(button(logo, _("Recovery"), self.go_home, "home"))
        # Programs opened from this screen, to bring them back to the front.
        self.running = Gtk.Box(spacing=6)
        self.running_buttons: dict[int, Gtk.Button] = {}
        dock.append(self.running)
        dock.append(Gtk.Box(hexpand=True))
        self.network_icon = Gtk.Image()
        self.update_network_icon()
        dock.append(button(self.network_icon, self.network_label, self.open_network))
        dock.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        dock.append(
            session_button(
                "system-log-out-symbolic",
                _("Back to login"),
                lambda: self.confirm(
                    _("Go back to the login screen?"), _("Back to login"), self.close
                ),
            )
        )
        dock.append(
            session_button(
                "system-reboot-symbolic",
                _("Restart"),
                lambda: self.confirm(
                    _("Restart the computer?"),
                    _("Restart"),
                    lambda: self.power("Reboot"),
                ),
            )
        )
        dock.append(
            session_button(
                "system-shutdown-symbolic",
                _("Shut down"),
                lambda: self.confirm(
                    _("Shut down the computer?"),
                    _("Shut down"),
                    lambda: self.power("PowerOff"),
                ),
            )
        )
        return dock

    def program_started(self, pid: int, argv: tuple[str, ...]) -> None:
        if not windows.kwin_running():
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
        widget = Gtk.Button(
            child=box, css_classes=["flat", "running"], tooltip_text=name
        )

        def clicked(*_args) -> None:
            # Only KWin raises windows for us, and KWin always gives the panel.
            LayerShell.set_keyboard_mode(self.panel, LayerShell.KeyboardMode.ON_DEMAND)
            windows.raise_kwin(pid)

        widget.connect("clicked", clicked)
        self.running_buttons[pid] = widget
        self.running.append(widget)

    def program_ended(self, pid: int) -> None:
        widget = self.running_buttons.pop(pid, None)
        if widget:
            self.running.remove(widget)

    def go_home(self) -> None:
        self.nav.pop_to_tag("home")

    def update_network_icon(self) -> None:
        kind = checks.connection_type()
        self.network_icon.set_from_icon_name(
            {
                "802-3-ethernet": "network-wired-symbolic",
                "802-11-wireless": "network-wireless-symbolic",
            }.get(
                kind,
                "network-offline-symbolic"
                if not kind
                else "network-transmit-receive-symbolic",
            )
        )
        self.network_label.set_label(
            {
                "802-3-ethernet": _("Internet by cable"),
                "802-11-wireless": _("Wi-Fi"),
                "": _("No internet"),
            }.get(kind, _("Connected"))
        )

    def confirm(self, heading: str, action: str, run: Callable[[], None]) -> None:
        """Ask before leaving: programs opened here close with the session,
        and one of them may be changing the system (Pamac, a terminal)."""
        dialog = Adw.AlertDialog(
            heading=heading,
            body=_("The programs opened from this screen will be closed."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("go", action)
        dialog.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, r: r == "go" and run())
        dialog.present(self)

    # Launchers -------------------------------------------------------------

    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=text, timeout=5))

    def launch(self, commands: tuple[tuple[str, ...], ...], missing: str) -> None:
        if not desktop.launch(commands, self.program_started, self.program_ended):
            self.toast(missing)

    def open_network(self) -> None:
        if not desktop.open_network(
            self.desktop, self.program_started, self.program_ended
        ):
            self.toast(_("No network settings program is installed."))

    def open_files(self) -> None:
        self.launch(
            desktop.tools(self.desktop, "files"), _("No file manager is installed.")
        )

    def toggle_screen_reader(self) -> None:
        if shutil.which("orca") is None:
            self.toast(_("The screen reader (Orca) is not installed."))
            return
        settings = Gio.Settings.new("org.gnome.desktop.a11y.applications")
        enabled = not settings.get_boolean("screen-reader-enabled")
        settings.set_boolean("screen-reader-enabled", enabled)
        if enabled:
            desktop.launch((("orca", "--replace"),))
            return
        # Nothing watches the key outside GNOME Shell, so Orca is asked to quit.
        Gio.bus_get_sync(Gio.BusType.SESSION).call(
            "org.gnome.Orca1.Service",
            "/org/gnome/Orca1/Service",
            "org.gnome.Orca1.Service",
            "Quit",
            None,
            None,
            Gio.DBusCallFlags.NO_AUTO_START,
            -1,
            None,
            self._screen_reader_quit_done,
        )

    def _screen_reader_quit_done(
        self, bus: Gio.DBusConnection, result: Gio.AsyncResult
    ) -> None:
        try:
            bus.call_finish(result)
        except GLib.Error as error:
            # Orca not running is the state asked for.
            if not error.matches(Gio.DBusError.quark(), Gio.DBusError.SERVICE_UNKNOWN):
                self.toast(_("The screen reader did not stop: %s") % error.message)

    def power(self, method: str) -> None:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        bus.call(
            "org.freedesktop.login1",
            "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager",
            method,
            GLib.Variant("(b)", (True,)),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            self._power_done,
        )

    def _power_done(self, bus: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
        try:
            bus.call_finish(result)
        except GLib.Error as error:
            self.toast(_("The computer refused: %s") % error.message)

    # Progress and result ---------------------------------------------------

    def run_steps(
        self, title: str, steps: list[Step], success: str, restart: bool = False
    ) -> None:
        """Run the steps one after the other on a page that cannot be left,
        with the dock and the window's closing held, then show the result. A
        step reports True, False when it failed, or None when the person
        cancelled the password dialog."""
        spinner = Adw.Spinner(
            width_request=40, height_request=40, halign=Gtk.Align.START
        )
        current = label(_("Starting…"), "tile-text")
        log = Gtk.TextView(
            editable=False,
            monospace=True,
            css_classes=["log"],
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
        )
        details = Gtk.Expander(
            label=_("Show details"),
            child=Gtk.ScrolledWindow(child=log, min_content_height=240),
        )
        warning = label(_("Do not turn off the computer."), "tile-title")
        progress = page(title, spinner, current, warning, details)
        progress.set_can_pop(False)
        self.nav.push(progress)
        self.set_busy(True)

        def add(line: str) -> None:
            buffer = log.get_buffer()
            buffer.insert(buffer.get_end_iter(), line + "\n")
            current.set_label(line[:120])

        def run(index: int, ok: bool | None) -> None:
            if ok is None:
                self.set_busy(False)
                progress.set_can_pop(True)
                self.nav.pop()
                return
            if not ok or index == len(steps):
                self.set_busy(False)
                self.show_result(
                    ok, success, log.get_buffer().get_property("text"), restart
                )
                return
            steps[index](lambda result: run(index + 1, result), add)

        run(0, True)

    def panel_window(self, app: Adw.Application) -> Gtk.Window:
        """The dock as a panel along the bottom edge that windows leave free.
        F6 moves the keyboard to it and back, as on the desktop's own panel."""
        panel = Gtk.Window(application=app, title=_("Recovery panel"))
        panel.set_child(self.dock_box)
        LayerShell.init_for_window(panel)
        LayerShell.set_namespace(panel, "big-recovery-panel")
        LayerShell.set_layer(panel, LayerShell.Layer.TOP)
        for edge in (
            LayerShell.Edge.BOTTOM,
            LayerShell.Edge.LEFT,
            LayerShell.Edge.RIGHT,
        ):
            LayerShell.set_anchor(panel, edge, True)
        LayerShell.auto_exclusive_zone_enable(panel)
        LayerShell.set_keyboard_mode(panel, LayerShell.KeyboardMode.ON_DEMAND)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)
        keys.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("F6"),
                action=Gtk.CallbackAction.new(self.focus_panel),
            )
        )
        self.add_controller(keys)
        panel_keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)
        panel_keys.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("F6|Escape"),
                action=Gtk.CallbackAction.new(self.leave_panel),
            )
        )
        panel.add_controller(panel_keys)
        panel.present()
        return panel

    def on_close_request(self, *_args) -> bool:
        # Leaving now would end the session in the middle of a change.
        if self.busy:
            return True
        # The application, and with it the session, ends with its last window.
        if self.panel is not None:
            self.panel.destroy()
        return False

    def focus_panel(self, *_args) -> bool:
        # Exclusive until the person leaves it. KWin and big-compositor read a
        # panel's keyboard mode when it maps, so the panel maps again.
        LayerShell.set_keyboard_mode(self.panel, LayerShell.KeyboardMode.EXCLUSIVE)
        self.panel.set_visible(False)
        self.panel.set_visible(True)
        self.dock_box.child_focus(Gtk.DirectionType.TAB_FORWARD)
        return True

    def leave_panel(self, *_args) -> bool:
        """Give the keyboard back to the window and bring the window up."""
        if self.panel is not None:
            # The token is asked for while the panel still holds the keyboard,
            # so the compositor hands the keyboard to the window.
            context = self.panel.get_display().get_app_launch_context()
            self.set_startup_id(context.get_startup_notify_id(None, []))
            LayerShell.set_keyboard_mode(self.panel, LayerShell.KeyboardMode.ON_DEMAND)
            self.present()
        return True

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.dock_box.set_sensitive(not busy)

    def show_result(
        self, ok: bool, success: str, details: str, restart: bool = False
    ) -> None:
        if ok and restart:
            result = page(
                _("Done"),
                chip("emblem-ok-symbolic", "green"),
                choice(
                    _("Done"),
                    success,
                    _("Restart now"),
                    lambda: self.power("Reboot"),
                    primary=True,
                ),
            )
        elif ok:
            result = page(
                _("Done"),
                chip("emblem-ok-symbolic", "green"),
                choice(
                    _("Done"), success, _("Back to start"), self.refresh, primary=True
                ),
            )
        else:
            log = label(details[-1500:], "log")
            log.set_selectable(True)
            result = page(
                _("It did not work"),
                chip("dialog-warning-symbolic", "red"),
                choice(
                    _("It did not work"),
                    _("Show this screen to someone who can help, or try again."),
                    _("Ask for help"),
                    lambda: self.nav.push(self.help_page()),
                    primary=True,
                ),
                Gtk.Expander(label=_("Show details"), child=log),
            )
        self.home = self.home_page()
        self.nav.replace([self.home, result])
        self.run_checks()

    def root_step(self, args: list[str]) -> Step:
        def step(done: Callable[[bool], None], line: Callable[[str], None]) -> None:
            def finished(status: int) -> None:
                if status == actions.PKEXEC_DISMISSED:
                    done(None)
                    return
                if status == actions.PKEXEC_NOT_AUTHORIZED:
                    line(
                        _(
                            "This needs the password of an administrator of this computer."
                        )
                    )
                done(status == 0)

            actions.run_root(args, line, finished)

        return step

    def local_step(self, description: str, work: Callable[[], None]) -> Step:
        def step(done: Callable[[bool], None], line: Callable[[str], None]) -> None:
            line(description)

            def run() -> None:
                try:
                    work()
                except OSError as error:
                    message = str(error)
                    GLib.idle_add(lambda: (line(message), done(False)))
                    return
                GLib.idle_add(done, True)

            threading.Thread(target=run, daemon=True).start()

        return step

    # Pages -----------------------------------------------------------------

    def disk_page(self) -> Adw.NavigationPage:
        items = (
            (
                "packages",
                _("Copies of installed programs"),
                _("Old versions kept after updates. They can be downloaded again."),
                True,
            ),
            (
                "journal",
                _("Old system records"),
                _("Technical notes older than 7 days."),
                True,
            ),
            (
                "cache",
                _("Temporary files"),
                _("Created by programs and created again when needed."),
                True,
            ),
            ("trash", _("Trash"), _("Files you already deleted."), False),
        )
        group = Adw.PreferencesGroup()
        rows: dict[str, Adw.SwitchRow] = {}
        for key, title, text, active in items:
            rows[key] = Adw.SwitchRow(
                title=title, subtitle=_("Measuring…"), active=active
            )
            group.add(rows[key])
        sizes: dict[str, int] = {}
        free_button = Gtk.Button(
            label=_("Free space"),
            halign=Gtk.Align.START,
            css_classes=["primary"],
            sensitive=False,
        )

        def update_total(*_args) -> None:
            if not sizes:
                return
            total = sum(sizes[key] for key, row in rows.items() if row.get_active())
            free_button.set_label(_("Free %s") % GLib.format_size(total))
            free_button.set_sensitive(total > 0)

        def measured(result: dict[str, int]) -> None:
            sizes.update(result)
            for key, _title, text, _active in items:
                rows[key].set_subtitle(
                    _("%(size)s · %(what)s")
                    % {"size": GLib.format_size(sizes[key]), "what": text}
                )
            update_total()

        def measure() -> None:
            result = {
                "packages": actions.removable_package_cache(),
                "journal": actions.old_journal(),
                "cache": actions.tree_size(actions.USER_CACHE),
                "trash": actions.tree_size(actions.TRASH),
            }
            GLib.idle_add(measured, result)

        threading.Thread(target=measure, daemon=True).start()
        for row in rows.values():
            row.connect("notify::active", update_total)

        def free(*_args) -> None:
            chosen = {key for key, row in rows.items() if row.get_active()}
            # The person's own files first: they need no password and no
            # package lock. One password for both system parts.
            steps: list[Step] = []
            if "cache" in chosen:
                steps.append(
                    self.local_step(
                        _("Deleting temporary files"),
                        lambda: actions.empty_dir(actions.USER_CACHE),
                    )
                )
            if "trash" in chosen:
                steps.append(
                    self.local_step(_("Emptying the trash"), actions.empty_trash)
                )
            system = [part for part in ("journal", "packages") if part in chosen]
            if system:
                steps.append(self.root_step(["free-space", *system]))
            self.run_steps(
                _("Freeing space"),
                steps,
                _("The space was freed. You can go on to the next item."),
            )

        free_button.connect("clicked", free)
        return page(
            _("Free space"),
            label(
                _(
                    "Choose what can be deleted. Documents, photos and music are not "
                    "on this list."
                ),
                "tile-text",
            ),
            group,
            free_button,
            label(_("Only what is switched on is deleted."), "caption", "muted"),
        )

    def update_page(self) -> Adw.NavigationPage:
        waiting = self.has("network")
        children = [
            label(
                _(
                    "When an update stops in the middle, some programs are left half "
                    "replaced and the computer may not start the desktop."
                ),
                "tile-text",
            ),
        ]
        if waiting:
            children.append(
                choice(
                    _("Connect to the internet first"),
                    _("Wi-Fi, a network cable or a phone over USB."),
                    _("Connect"),
                    self.open_network,
                    primary=True,
                )
            )
        children.append(
            choice(
                _("Finish the update"),
                _(
                    "Downloads and installs what is missing. Takes several minutes and needs "
                    "internet."
                ),
                _("Finish update"),
                lambda: self.run_steps(
                    _("Finishing the update"),
                    [self.root_step(["finish-update"])],
                    _("The update is finished. Restart the computer to use it."),
                    restart=True,
                ),
                primary=not waiting,
            )
        )
        return page(_("The update stopped halfway"), *children)

    def video_page(self) -> Adw.NavigationPage:
        children = [
            label(
                _(
                    "The program that makes the video card show the image did not "
                    "start. Choose one way, in this order."
                ),
                "tile-text",
            ),
            choice(
                _("Install the video card program again"),
                _(
                    "Opens the Driver Manager, which installs the recommended driver. "
                    "Needs internet."
                ),
                _("Open"),
                lambda: self.launch(
                    (("big-driver-manager", "--page", "video"),),
                    _("The Driver Manager is not installed."),
                ),
                primary=True,
            ),
        ]
        if actions.safe_graphics_available():
            children.append(
                choice(
                    _("Start once without the video card"),
                    _(
                        "The image is slower, for this one start only. Restarts the computer."
                    ),
                    _("Prepare"),
                    lambda: self.run_steps(
                        _("Preparing the next start"),
                        [self.root_step(["next-boot-safe-graphics"])],
                        _("The next start uses the screen without the video card."),
                        restart=True,
                    ),
                )
            )
        if any(not running for _name, running in actions.kernels()):
            children.append(
                choice(
                    _("Start with an earlier version of the system"),
                    _("Uses the system core from before the update, for one start."),
                    _("Choose"),
                    lambda: self.nav.push(self.kernel_page()),
                )
            )
        return page(_("Video card"), *children)

    def kernel_page(self) -> Adw.NavigationPage:
        children = []
        for name, running in actions.kernels():
            if running:
                children.append(
                    choice(
                        _("System core %s") % name,
                        _("The version in use now."),
                        None,
                        None,
                    )
                )
                continue
            children.append(
                choice(
                    _("System core %s") % name,
                    _("Used for the next start only. Restarts the computer."),
                    _("Use"),
                    lambda k=name: self.run_steps(
                        _("Preparing the next start"),
                        [self.root_step(["next-boot-kernel", k])],
                        _("The next start uses this version."),
                        restart=True,
                    ),
                )
            )
        return page(_("Earlier versions of the system"), *children)

    def display_page(self) -> Adw.NavigationPage:
        def reset() -> None:
            try:
                actions.reset_display(self.desktop)
            except (OSError, GLib.Error) as error:
                self.show_result(False, "", str(error))
                return
            self.show_result(
                True,
                _("The screen returns to the recommended size at the next login."),
                "",
            )

        title = _("The image is too big, too small or turned")
        return page(
            title,
            choice(
                _("Return the screen to the recommended size"),
                _(
                    "Removes the saved resolution, scale, rotation and zoom of your "
                    "desktop."
                ),
                _("Return to recommended"),
                reset,
                primary=True,
            ),
        )

    def desktop_page(self) -> Adw.NavigationPage:
        children = []
        has_layouts = desktop.installed(self.desktop.layouts) is not None
        if has_layouts:
            children.append(
                choice(
                    _("Choose a desktop layout"),
                    _("One click puts the panel, the menu and the icons in place."),
                    _("Choose"),
                    lambda: self.launch(
                        self.desktop.layouts,
                        _("The desktop layouts are not installed."),
                    ),
                    primary=True,
                )
            )
        children.append(
            choice(
                _("Restore a program's settings"),
                _("Returns the settings of the programs you choose to the original."),
                _("Open"),
                lambda: self.launch(
                    (("biglinux-config",),), _("BigLinux Config is not installed.")
                ),
                primary=not has_layouts,
            )
        )
        return page(_("The desktop freezes or looks messy"), *children)

    def screen_page(self) -> Adw.NavigationPage:
        return page(
            _("The screen looks wrong"),
            choice(
                _("The screen goes black"),
                _(
                    "Options for the video card: a start without its driver, an earlier system core, the Driver Manager."
                ),
                _("See options"),
                lambda: self.nav.push(self.video_page()),
                primary=True,
            ),
            choice(
                _("Too big, too small, rotated or zoomed in"),
                _("Puts resolution, scale, zoom and rotation back to the defaults."),
                _("See options"),
                lambda: self.nav.push(self.display_page()),
            ),
        )

    def help_page(self) -> Adw.NavigationPage:
        """The forum and the Telegram group as codes for a phone, which works
        when this computer's browser and password wallet do not, and the
        computer's report as a link to send them."""
        cards = Gtk.Box(spacing=16, homogeneous=True)
        help_cards = []
        for title, url, note in (
            (
                _("BigLinux forum"),
                "https://forum.biglinux.com.br",
                _("Create a topic telling what happened. The answers stay saved."),
            ),
            (
                _("Telegram group"),
                "https://t.me/biglinux",
                _("Talk with the community in real time. Good for quick questions."),
            ),
        ):
            help_cards.append(self.help_card(title, url, note))
            cards.append(help_cards[-1])
        tell = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["help-box"]
        )
        tell.append(label(_("What to tell"), "help-box-title"))
        for line in (
            _(
                "1. What you did before the problem (for example: updated and turned off)."
            ),
            _("2. What appears on the screen after you log in."),
            _("3. The link to the computer's report."),
        ):
            tell.append(label(line, "help-box-text"))
        report = Gtk.Box(spacing=16, css_classes=["help-box"])
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        texts.append(label(_("Computer report"), "help-box-title"))
        texts.append(
            label(
                _("Without serial numbers, MAC or IP addresses."),
                "help-box-text",
                chars=40,
            )
        )
        link = label("", "help-url", wrap=False)
        link.set_selectable(True)
        link.set_visible(False)
        texts.append(link)
        buttons = Gtk.Box(spacing=8)
        create = named_button(
            _("Create the report link"), _("Create the report link"), "primary"
        )
        save = named_button(
            _("Save to a file"), _("Save the report to a file"), "ghost"
        )
        waiting = Adw.Spinner(width_request=20, height_request=20, visible=False)
        buttons.append(create)
        buttons.append(save)
        buttons.append(waiting)
        texts.append(buttons)
        report.append(texts)
        code_box = Gtk.Box(valign=Gtk.Align.CENTER)
        report.append(code_box)

        def uploaded(process: Gio.Subprocess, result: Gio.AsyncResult) -> None:
            ok, out, err = process.communicate_utf8_finish(result)
            create.set_sensitive(True)
            waiting.set_visible(False)
            if not (ok and process.get_successful() and out.strip()):
                self.toast(err.strip() or _("The report could not be sent."))
                return
            url = out.strip()
            link.set_label(url.removeprefix("https://"))
            link.set_visible(True)
            child = code_box.get_first_child()
            if child:
                code_box.remove(child)
            qr = qr_code(url)
            if qr:
                qr.add_css_class("help-qr")
                code_box.append(qr)

        def upload() -> None:
            create.set_sensitive(False)
            waiting.set_visible(True)
            self.run_report(["--upload-report"], uploaded)

        def show() -> None:
            folder = Path(GLib.get_user_cache_dir()) / "big-recovery"
            folder.mkdir(exist_ok=True)
            path = folder / "big-hardware-info.html"

            def saved(process: Gio.Subprocess, result: Gio.AsyncResult) -> None:
                ok, _out, err = process.communicate_utf8_finish(result)
                if not (ok and process.get_successful()):
                    self.toast(err.strip() or _("The report could not be made."))
                    return
                Gtk.FileLauncher.new(Gio.File.new_for_path(str(path))).launch(
                    self, None, None
                )

            self.run_report(["--save-report", str(path)], saved)

        def create_link() -> None:
            # The report goes to a service on the internet: only once the
            # person knows where and for how long.
            dialog = Adw.AlertDialog(
                heading=_("Send the report to filebin.net?"),
                body=_(
                    "filebin.net is a public service on the internet: anyone with "
                    "the link can open the report, and the service deletes it after "
                    "6 days."
                ),
            )
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("show", _("Only show it"))
            dialog.add_response("send", _("Send"))
            dialog.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_close_response("cancel")

            def answered(_dialog: Adw.AlertDialog, response: str) -> None:
                if response == "send":
                    upload()
                elif response == "show":
                    show()

            dialog.connect("response", answered)
            dialog.present(self)

        def save_file() -> None:
            def chosen(dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
                try:
                    path = dialog.save_finish(result).get_path()
                except GLib.Error:
                    return  # the person cancelled the dialog
                self.run_report(
                    ["--save-report", path],
                    lambda p, r: self.toast(
                        _("Report saved.")
                        if p.communicate_utf8_finish(r)[0] and p.get_successful()
                        else _("The report could not be saved.")
                    ),
                )

            Gtk.FileDialog(initial_name="big-hardware-info.html").save(
                self, None, chosen
            )

        create.connect("clicked", lambda *_: create_link())
        save.connect("clicked", lambda *_: save_file())
        bottom = Gtk.Box(spacing=16, homogeneous=True)
        bottom.append(tell)
        bottom.append(report)
        medium = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 1000sp"))
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
        for box in (cards, bottom):
            medium.add_setter(box, "orientation", Gtk.Orientation.VERTICAL)
            narrow.add_setter(box, "orientation", Gtk.Orientation.VERTICAL)
        for box in (*help_cards, report):
            narrow.add_setter(box, "orientation", Gtk.Orientation.VERTICAL)
        return page(
            _("Ask for help"),
            label(
                _(
                    "Use your phone: it does not depend on this computer and works even if this one has no internet."
                ),
                "tile-text",
            ),
            cards,
            bottom,
            breakpoints=(medium, narrow),
        )

    def help_card(self, title: str, url: str, note: str) -> Gtk.Box:
        card = Gtk.Box(spacing=20, css_classes=["help-box", "help-card"], hexpand=True)
        qr = qr_code(url)
        if qr:
            qr.add_css_class("help-qr")
            card.append(qr)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        texts.append(label(title, "help-box-title"))
        texts.append(label(_("Point the phone's camera, or type:"), "help-box-text"))
        texts.append(label(url.removeprefix("https://"), "help-url", wrap=False))
        texts.append(label(note, "help-box-text", chars=30))
        browser = named_button(
            _("Open in this computer's browser"),
            f"{_("Open in this computer's browser")}: {title}",
            "ghost",
        )
        browser.set_halign(Gtk.Align.START)
        browser.set_margin_top(6)
        browser.connect(
            "clicked", lambda *_: Gtk.UriLauncher.new(url).launch(self, None, None)
        )
        texts.append(browser)
        card.append(texts)
        return card

    def run_report(self, args: list[str], done) -> None:
        if not shutil.which("big-hardware-info"):
            self.toast(_("Big Hardware Info is not installed."))
            return
        process = Gio.Subprocess.new(
            ["big-hardware-info", *args],
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
        )
        process.communicate_utf8_async(None, None, done)

    def save_text(self, name: str, text: str) -> None:
        def chosen(dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return  # the person cancelled the dialog
            file.replace_contents(
                text.encode("utf-8"),
                None,
                False,
                Gio.FileCreateFlags.REPLACE_DESTINATION,
                None,
            )
            self.toast(_("Summary saved."))

        Gtk.FileDialog(initial_name=name).save(self, None, chosen)

    def restore_page(self) -> Adw.NavigationPage:
        children = [
            label(
                _(
                    "A restore point brings the system back to how it was on that day. "
                    "Programs and updates installed after it are undone."
                ),
                "tile-text",
            ),
        ]
        children.append(
            choice(
                _("Choose a restore point"),
                _("Opens the restore points of this computer."),
                _("Open"),
                lambda: self.launch(
                    (("big-btrfs-snapshot-gtk",),),
                    _("Restore points are not installed."),
                ),
                primary=True,
            )
        )
        children.append(
            label(
                _(
                    "Restore points also appear in the menu shown when the "
                    "computer starts."
                ),
                "tile-text",
            )
        )
        return page(_("Go back to an earlier day"), *children)
