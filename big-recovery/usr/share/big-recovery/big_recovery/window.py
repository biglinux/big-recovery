"""The recovery screen: what was found, in order, and one page per fix."""

from __future__ import annotations

import gettext
import shutil
import threading
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from big_recovery import actions, checks, desktop, wifi_agent

_ = gettext.gettext
ngettext = gettext.ngettext

STYLE = Path(__file__).with_name("style.css")
FORUM = "https://forum.biglinux.com.br"
QR_BYTES = 600

Step = Callable[[Callable[[bool], None], Callable[[str], None]], None]


def label(
    text: str, *classes: str, wrap: bool = True, chars: int | None = None
) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=0, wrap=wrap, css_classes=list(classes))
    if chars:
        widget.set_max_width_chars(chars)
    return widget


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


def page(title: str, *children: Gtk.Widget) -> Adw.NavigationPage:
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
    view.add_top_bar(
        Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
    )
    return Adw.NavigationPage(title=title, child=view)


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
        super().__init__(application=app, title=_("System Recovery"))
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
        root.append(self.dock_box)
        self.set_content(root)
        # Leaving now would end the session in the middle of a change.
        self.connect("close-request", lambda *_: self.busy)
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

    def on_network_state(
        self,
        _bus: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _interface: str,
        _signal: str,
        parameters: GLib.Variant,
    ) -> None:
        connected = parameters.unpack()[0] == checks.NM_CONNECTED_GLOBAL
        self.network_label.set_label(_("Connected") if connected else _("No internet"))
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
        self.findings = checks.all_findings()
        connected = not self.has("network")
        self.network_label.set_label(_("Connected") if connected else _("No internet"))
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            valign=Gtk.Align.CENTER,
            margin_top=28,
            margin_bottom=12,
            margin_start=32,
            margin_end=32,
        )
        head = Gtk.Box(spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.append(label(_("SYSTEM RECOVERY"), "eyebrow", wrap=False))
        titles.append(label(_("Start here"), "section", wrap=False))
        head.append(titles)
        head.append(Gtk.Box(hexpand=True))
        count = len(self.findings)
        if count:
            found = label(
                ngettext(
                    "%d problem found",
                    "%d problems, in the order they need to be fixed",
                    count,
                )
                % count,
                "muted",
                wrap=False,
            )
            found.set_valign(Gtk.Align.CENTER)
            head.append(found)
            if any(f.kind in ("disk", "update") for f in self.findings):
                run_all = Gtk.Button(
                    label=_("Fix all in order"),
                    css_classes=["ghost"],
                    valign=Gtk.Align.CENTER,
                )
                run_all.update_property(
                    [Gtk.AccessibleProperty.DESCRIPTION],
                    [
                        _(
                            "Frees system space and finishes the update. Asks before anything else."
                        )
                    ],
                )
                run_all.connect("clicked", lambda *_: self.fix_all())
                head.append(run_all)
        column.append(head)

        if count:
            column.append(self.stepper(count))
            steps = Gtk.Box(spacing=16, homogeneous=True)
            current_given = False
            for number, finding in enumerate(self.findings, 1):
                waiting = finding.kind == "update" and self.has("network")
                current = not current_given and not waiting
                current_given = current_given or current
                steps.append(self.step_tile(finding, current, waiting))
            column.append(steps)
        else:
            column.append(
                label(
                    _(
                        "No problem was found automatically. "
                        "Choose below what you are seeing."
                    ),
                    "tile-text",
                )
            )

        more = label(_("MORE OPTIONS"), "eyebrow", wrap=False)
        more.set_margin_top(18)
        column.append(more)
        column.append(
            tile_grid(
                [
                    option_tile(
                        "folder-documents-symbolic",
                        "green",
                        _("Save my files"),
                        _("Copy documents and photos to a USB stick."),
                        self.open_files,
                    ),
                    option_tile(
                        "edit-find-symbolic",
                        "blue",
                        _("Choose by what I see"),
                        _("Screen, internet, disk, update or image size."),
                        lambda: self.nav.push(self.symptoms_page()),
                    ),
                    option_tile(
                        "help-browser-symbolic",
                        "orange",
                        _("Ask for help"),
                        _("A summary to send from your phone."),
                        lambda: self.nav.push(self.help_page()),
                    ),
                    option_tile(
                        "document-open-recent-symbolic",
                        "slate",
                        _("Go back to an earlier day"),
                        _("Undoes changes to the system made after that day."),
                        lambda: self.nav.push(self.restore_page()),
                    ),
                ]
            )
        )
        scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=Adw.Clamp(maximum_size=1120, child=column),
        )
        return Adw.NavigationPage(
            title=_("System Recovery"), child=scroller, tag="home"
        )

    def fix_all(self) -> None:
        """The fixes that delete nothing of the person's and can be done
        again, in order: space (temporary files, old package copies and
        records; never the trash), then the update. No internet stops it at
        the network settings; the video driver always asks."""
        if self.has("update") and self.has("network"):
            self.open_network()
            self.toast(
                _("Connect to the internet, then choose Fix all in order again.")
            )
            return
        steps: list[Step] = []
        if self.has("disk"):
            steps.append(
                self.local_step(
                    _("Deleting temporary files"),
                    lambda: actions.empty_dir(actions.USER_CACHE),
                )
            )
            steps.append(self.root_step(["free-space", "journal", "packages"]))
        if self.has("update"):
            steps.append(self.root_step(["finish-update"]))
        self.run_steps(
            _("Fixing in order"),
            steps,
            _("Check the items that are left, if any."),
            restart=self.has("update"),
        )

    def has(self, kind: str) -> bool:
        return any(f.kind == kind for f in self.findings)

    def stepper(self, count: int) -> Gtk.Grid:
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=16)
        for index in range(count):
            cell = Gtk.Box()
            node = Gtk.Label(label=str(index + 1), css_classes=["node"])
            if index == 0:
                node.add_css_class("current")
            cell.append(node)
            if index < count - 1:
                cell.append(
                    Gtk.Box(
                        css_classes=["rail"],
                        hexpand=True,
                        valign=Gtk.Align.CENTER,
                        margin_start=8,
                    )
                )
            grid.attach(cell, index, 0, 1, 1)
        return grid

    def step_tile(
        self, finding: checks.Finding, current: bool, waiting: bool
    ) -> Gtk.Box:
        kind, detail = finding.kind, finding.detail
        extra = None
        if kind == "disk":
            icon, color, state, level = (
                "drive-harddisk-symbolic",
                "orange",
                _("FULL"),
                "warn",
            )
            title = _("The disk is full")
            text = _("Shows what takes up space. You choose what to delete.")
            action, run = _("Fix"), lambda: self.nav.push(self.disk_page())
            used = detail["used"] / detail["total"]
            bar = Gtk.LevelBar(
                min_value=0, max_value=1, value=used, css_classes=["disk"]
            )
            for name in ("low", "high", "full"):
                bar.remove_offset_value(name)
            extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            extra.append(bar)
            extra.append(
                label(
                    _("%(percent)d%% used · %(free)s free of %(total)s")
                    % {
                        "percent": round(used * 100),
                        "free": GLib.format_size(detail["free"]),
                        "total": GLib.format_size(detail["total"]),
                    },
                    "caption",
                    "muted",
                )
            )
        elif kind == "network":
            icon, color, level = "network-wireless-offline-symbolic", "red", "bad"
            state, title = _("NO CONNECTION"), _("No internet")
            text = _("Connect to Wi-Fi, a network cable or a phone over USB.")
            action, run = _("Connect"), self.open_network
        elif kind == "update":
            icon, color = "system-software-update-symbolic", "blue"
            title = _("The update stopped halfway")
            if waiting:
                network_number = next(
                    i for i, f in enumerate(self.findings, 1) if f.kind == "network"
                )
                state, level = _("WAITING"), "wait"
                text = _("Needs internet. Fix item %d first.") % network_number
            else:
                state, level = _("INTERRUPTED"), "bad"
                text = _("Finishes the update where it stopped.")
            action, run = _("See what to do"), lambda: self.nav.push(self.update_page())
        else:
            icon, color, level = "video-display-symbolic", "purple", "warn"
            title = _("The screen goes black")
            if detail["safe_video"]:
                state = _("SAFE MODE")
                text = _("The screen is drawn without the video card, more slowly.")
            else:
                state = _("NO DRIVER")
                text = _("The video card is missing the program that shows the image.")
            action, run = _("See what to do"), lambda: self.nav.push(self.video_page())

        tile = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            css_classes=["tile"],
            hexpand=True,
        )
        if current:
            tile.add_css_class("current")
        if waiting:
            tile.add_css_class("waiting")
        top = Gtk.Box(spacing=12)
        top.append(chip(icon, color))
        top.append(Gtk.Box(hexpand=True))
        state_label = label(state, "state", level, wrap=False)
        state_label.set_valign(Gtk.Align.CENTER)
        top.append(state_label)
        tile.append(top)
        tile.append(label(title, "tile-title", chars=18))
        tile.append(label(text, "tile-text", chars=24))
        if extra:
            tile.append(extra)
        tile.append(Gtk.Box(vexpand=True))
        if not waiting:
            button = named_button(
                action, f"{action}: {title}", "primary" if current else "ghost"
            )
            button.set_halign(Gtk.Align.START)
            button.connect("clicked", lambda *_: run())
            tile.append(button)
        return tile

    def dock(self) -> Gtk.Box:
        dock = Gtk.Box(spacing=2, css_classes=["dock"], halign=Gtk.Align.CENTER)

        def button(
            icon: str, text: str | Gtk.Label, on_click: Callable[[], None]
        ) -> Gtk.Button:
            box = Gtk.Box(spacing=8)
            box.append(Gtk.Image(icon_name=icon))
            box.append(text if isinstance(text, Gtk.Label) else Gtk.Label(label=text))
            widget = Gtk.Button(child=box, css_classes=["flat"])
            widget.connect("clicked", lambda *_: on_click())
            return widget

        dock.append(
            button(
                "applications-engineering-symbolic",
                _("Advanced"),
                lambda: self.nav.push(self.advanced_page()),
            )
        )
        dock.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        dock.append(
            button("network-wireless-symbolic", self.network_label, self.open_network)
        )
        dock.append(
            button(
                "preferences-desktop-accessibility-symbolic",
                _("Screen reader"),
                self.toggle_screen_reader,
            )
        )
        dock.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        dock.append(button("system-log-out-symbolic", _("Back to login"), self.close))
        dock.append(
            button("system-reboot-symbolic", _("Restart"), lambda: self.power("Reboot"))
        )
        dock.append(
            button(
                "system-shutdown-symbolic",
                _("Shut down"),
                lambda: self.power("PowerOff"),
            )
        )
        return dock

    # Launchers -------------------------------------------------------------

    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=text, timeout=5))

    def launch(self, commands: tuple[tuple[str, ...], ...], missing: str) -> None:
        if not desktop.launch(commands):
            self.toast(missing)

    def open_network(self) -> None:
        if not desktop.open_network(self.desktop):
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
        progress = page(
            title, label(title, "detail-title"), spinner, current, warning, details
        )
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
            label(_("Free space"), "detail-title"),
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
            label(_("The update stopped halfway"), "detail-title"),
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
            label(_("The screen goes black"), "detail-title"),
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
        return page(_("The screen goes black"), *children)

    def kernel_page(self) -> Adw.NavigationPage:
        children = [label(_("Earlier versions of the system"), "detail-title")]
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
            label(title, "detail-title"),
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
        title = _("The desktop freezes or looks messy")
        return page(
            title,
            label(title, "detail-title"),
            choice(
                _("Restore desktop settings"),
                _(
                    "Opens BigLinux Config, which returns desktop and program settings "
                    "to their original state."
                ),
                _("Open"),
                lambda: self.launch(
                    (("biglinux-config",),), _("BigLinux Config is not installed.")
                ),
                primary=True,
            ),
        )

    def symptoms_page(self) -> Adw.NavigationPage:
        tiles = [
            option_tile(
                "video-display-symbolic",
                "purple",
                _("The screen goes black"),
                _("Or shows the image wrong."),
                lambda: self.nav.push(self.video_page()),
            ),
            option_tile(
                "system-software-update-symbolic",
                "blue",
                _("The update stopped halfway"),
                _("Or the computer was turned off during it."),
                lambda: self.nav.push(self.update_page()),
            ),
            option_tile(
                "network-wireless-symbolic",
                "red",
                _("No internet"),
                _("Wi-Fi, cable or phone."),
                self.open_network,
            ),
            option_tile(
                "drive-harddisk-symbolic",
                "orange",
                _("The disk is full"),
                _("Programs do not open or do not save."),
                lambda: self.nav.push(self.disk_page()),
            ),
            option_tile(
                "preferences-desktop-display-symbolic",
                "slate",
                _("The image is too big, too small or turned"),
                _("Or the zoom does not go away."),
                lambda: self.nav.push(self.display_page()),
            ),
            option_tile(
                "preferences-desktop-symbolic",
                "green",
                _("The desktop freezes or looks messy"),
                _("Panels, icons or effects broke."),
                lambda: self.nav.push(self.desktop_page()),
            ),
        ]
        return page(
            _("Choose by what I see"),
            label(_("What are you seeing?"), "detail-title"),
            tile_grid(tiles, 3),
        )

    def help_page(self) -> Adw.NavigationPage:
        code = actions.help_code()
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.append(
            Adw.Spinner(width_request=32, height_request=32, halign=Gtk.Align.START)
        )
        save = Gtk.Button(
            label=_("Save the summary to a USB stick"),
            halign=Gtk.Align.START,
            css_classes=["ghost"],
            sensitive=False,
        )

        def ready(text: str) -> None:
            body.remove(body.get_first_child())
            qr = qr_code(text)
            if qr:
                body.append(qr)
            summary = label(text, "log")
            summary.set_selectable(True)
            body.append(Gtk.Expander(label=_("Show the summary"), child=summary))
            save.connect(
                "clicked", lambda *_: self.save_text(f"big-recovery-{code}.txt", text)
            )
            save.set_sensitive(True)

        # inxi and the journal take seconds: never on the main loop.
        findings, desktop_info = self.findings, self.desktop
        threading.Thread(
            target=lambda: GLib.idle_add(
                ready, actions.report(code, desktop_info, findings)
            ),
            daemon=True,
        ).start()
        return page(
            _("Ask for help"),
            label(_("Ask for help"), "detail-title"),
            label(
                _(
                    "Show this screen to someone who can help, or point your phone's camera "
                    "at the square to send the summary."
                ),
                "tile-text",
            ),
            label(code, "code"),
            body,
            save,
        )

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
            label(_("Go back to an earlier day"), "detail-title"),
            label(
                _(
                    "A restore point brings the system back to how it was on that day. "
                    "Programs and updates installed after it are undone."
                ),
                "tile-text",
            ),
        ]
        if shutil.which("timeshift-launcher") or shutil.which("timeshift-gtk"):
            children.append(
                choice(
                    _("Choose a restore point"),
                    _("Opens Timeshift with the restore points of this computer."),
                    _("Open"),
                    lambda: self.launch(
                        (("timeshift-launcher",), ("timeshift-gtk",)),
                        _("Timeshift is not installed."),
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

    def advanced_page(self) -> Adw.NavigationPage:
        d = self.desktop
        tiles = [
            option_tile(
                "utilities-terminal-symbolic",
                "slate",
                _("Terminal"),
                _("Commands, for those who know them."),
                lambda: self.launch(
                    desktop.tools(d, "terminal"), _("No terminal is installed.")
                ),
            ),
            option_tile(
                "video-display-symbolic",
                "purple",
                _("Driver Manager"),
                _("Video, Wi-Fi and printer drivers."),
                lambda: self.launch(
                    (("big-driver-manager",),),
                    _("The Driver Manager is not installed."),
                ),
            ),
            option_tile(
                "emblem-system-symbolic",
                "blue",
                _("Control Center"),
                _("Every setting of the system."),
                lambda: self.launch(
                    (("bigcontrolcenter",),) + desktop.tools(d, "settings"),
                    _("No settings program is installed."),
                ),
            ),
            option_tile(
                "web-browser-symbolic",
                "orange",
                _("BigLinux forum"),
                _("Questions and answers from the community."),
                lambda: Gtk.UriLauncher(uri=FORUM).launch(self, None, None),
            ),
        ]
        return page(
            _("Advanced"), label(_("Advanced"), "detail-title"), tile_grid(tiles)
        )
