"""The recovery window: the home page, the page of each repair, and what runs
the repair and shows how it ended."""

from __future__ import annotations

import gettext
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from big_recovery import actions, checks, desktop, wifi_agent
from big_recovery.help import help_page
from big_recovery.home import Entry, HomePage
from big_recovery.panel import Exit, Panel
from big_recovery.widgets import chip, choice, label, page
from big_recovery_kit import commands, interface

_ = gettext.gettext

# Takes what to call with its outcome and with each line it prints.
Step = Callable[[Callable[[bool | None], None], Callable[[str], None]], None]


class RecoveryWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(
            application=app,
            title=_("System Recovery"),
            width_request=360,
            height_request=360,
        )
        interface.load_style(Path(__file__).with_name("style.css"))
        self.desktop = desktop.last_desktop()
        self.nav = Adw.NavigationView(vexpand=True)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["page"])
        root.append(self.nav)
        self.busy = False
        self.panel = Panel(
            self,
            lambda: self.nav.pop_to_tag("home"),
            self.open_network,
            (
                Exit(
                    "system-log-out-symbolic",
                    _("Back to login"),
                    lambda: self.confirm(
                        _("Go back to the login screen?"),
                        _("Back to login"),
                        self.close,
                    ),
                ),
                Exit(
                    "system-reboot-symbolic",
                    _("Restart"),
                    lambda: self.confirm(
                        _("Restart the computer?"),
                        _("Restart"),
                        lambda: self.power("Reboot"),
                    ),
                ),
                Exit(
                    "system-shutdown-symbolic",
                    _("Shut down"),
                    lambda: self.confirm(
                        _("Shut down the computer?"),
                        _("Shut down"),
                        lambda: self.power("PowerOff"),
                    ),
                ),
            ),
        )
        if self.panel.strip is None:
            root.append(self.panel)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 700sp"))
        for text in self.panel.exit_labels:
            narrow.add_setter(text, "visible", False)
        self.add_breakpoint(narrow)
        self.set_content(root)
        self.connect("close-request", self.on_close_request)
        self.refresh()
        # The home page and the panel show the connection, so they follow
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

    def refresh(self, *above: Adw.NavigationPage) -> None:
        """Runs the checks again on a new home page, under the pages given."""
        self.home = HomePage(
            {
                "disk": self.open_free_space,
                "network": self.open_network,
                "update": lambda: self.nav.push(self.update_page()),
                "video": lambda: self.nav.push(self.video_page()),
            },
            self.ways(),
            self.tools(),
            self.panel.show_connection,
        )
        self.nav.replace([self.home, *above])
        self.home.run_checks()

    def on_network_state(
        self,
        _bus: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _interface: str,
        _signal: str,
        parameters: GLib.Variant,
    ) -> None:
        threading.Thread(
            target=lambda: GLib.idle_add(
                self.panel.show_connection, checks.connection_type()
            ),
            daemon=True,
        ).start()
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

    def ways(self) -> tuple[Entry, ...]:
        return (
            Entry(
                "screen",
                _("Screen problem"),
                _("Black, too big or too small, rotated or zoomed in."),
                lambda: self.nav.push(self.screen_page()),
            ),
            Entry(
                "desktop",
                _("Desktop problem"),
                _("It freezes, or the panel and the icons are gone or out of place."),
                lambda: self.nav.push(self.desktop_page()),
            ),
            Entry(
                "restore",
                _("Go back to an earlier day"),
                _("Undoes changes made to the system after that day."),
                lambda: self.nav.push(self.restore_page()),
            ),
            Entry(
                "help",
                _("Ask for help"),
                _("Forum and Telegram, from your phone."),
                lambda: self.nav.push(help_page(self)),
            ),
        )

    def tools(self) -> tuple[Entry, ...]:
        return (
            Entry(
                "folder-symbolic",
                _("My files"),
                _("Copy, view or delete files."),
                lambda: self.launch(
                    desktop.tools(self.desktop, "files"),
                    _("No file manager is installed."),
                ),
            ),
            Entry(
                "drive-harddisk-symbolic",
                _("Free up space"),
                _("See what takes the disk."),
                self.open_free_space,
            ),
            Entry(
                "system-software-install-symbolic",
                _("Programs"),
                _("Install or remove programs."),
                lambda: self.launch(
                    (("pamac-manager",),), _("Pamac is not installed.")
                ),
            ),
            Entry(
                "video-display-symbolic",
                _("Drivers"),
                _("Video, Wi-Fi and printer."),
                lambda: self.launch(
                    (("big-driver-manager",),),
                    _("The Driver Manager is not installed."),
                ),
            ),
            Entry(
                "computer-symbolic",
                _("Computer information"),
                _("To show whoever is helping."),
                lambda: self.launch(
                    (("big-hardware-info",),), _("Big Hardware Info is not installed.")
                ),
            ),
            Entry(
                "emblem-system-symbolic",
                _("Control Center"),
                _("All the settings."),
                lambda: self.launch(
                    (("bigcontrolcenter",), *desktop.tools(self.desktop, "settings")),
                    _("No settings program is installed."),
                ),
            ),
            Entry(
                "utilities-terminal-symbolic",
                _("Terminal"),
                _("For those who use commands."),
                lambda: self.launch(
                    desktop.tools(self.desktop, "terminal"),
                    _("No terminal is installed."),
                ),
            ),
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

    def fail(self, message: str) -> None:
        interface.show_failure(self, message)

    def launch(self, commands: tuple[tuple[str, ...], ...], missing: str) -> None:
        if not desktop.launch(
            commands, self.panel.program_started, self.panel.program_ended
        ):
            self.fail(missing)

    def open_network(self) -> None:
        if not desktop.open_network(
            self.desktop, self.panel.program_started, self.panel.program_ended
        ):
            self.fail(_("No network settings program is installed."))

    def open_free_space(self) -> None:
        self.launch((("big-free-space-gtk",),), _("Free Up Space is not installed."))

    def toggle_screen_reader(self) -> None:
        if shutil.which("orca") is None:
            self.fail(_("The screen reader (Orca) is not installed."))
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
                self.fail(_("The screen reader did not stop: %s") % error.message)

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
            self.fail(_("The computer refused: %s") % error.message)

    def run_step(
        self, title: str, step: Step, success: str, restart: bool = False
    ) -> None:
        """Run the step on a page that cannot be left, with the dock and the
        window's closing held, then show the result. A step reports True, False
        when it failed, or None when the person cancelled the password dialog."""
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

        def add(line: str) -> None:
            buffer = log.get_buffer()
            buffer.insert(buffer.get_end_iter(), line + "\n")
            current.set_label(line[:120])

        def done(ok: bool | None) -> None:
            self.set_busy(False)
            if ok is None:
                progress.set_can_pop(True)
                self.nav.pop()
                return
            self.show_result(
                ok, success, log.get_buffer().get_property("text"), restart
            )

        # Begun earlier, a quick step would replace the page while it slides in.
        progress.connect("shown", lambda *_: step(done, add))
        self.set_busy(True)
        self.nav.push(progress)

    def on_close_request(self, *_args) -> bool:
        # Leaving now would end the session in the middle of a change.
        if self.busy:
            return True
        self.panel.close()
        return False

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.panel.set_sensitive(not busy)

    def show_result(self, ok: bool, success: str, details: str, restart: bool) -> None:
        title = _("Done") if ok else _("It did not work")
        if ok:
            button, action = _("Back to start"), self.refresh
            if restart:
                button, action = _("Restart now"), lambda: self.power("Reboot")
            result = page(
                title,
                chip("emblem-ok-symbolic", "green"),
                choice(title, success, button, action, primary=True),
            )
        else:
            log = label(details[-1500:], "log", selectable=True)
            result = page(
                title,
                chip("dialog-warning-symbolic", "red"),
                choice(
                    title,
                    _("Show this screen to someone who can help, or try again."),
                    _("Ask for help"),
                    lambda: self.nav.push(help_page(self)),
                    primary=True,
                ),
                Gtk.Expander(label=_("Show details"), child=log),
            )
        self.refresh(result)

    def root_step(self, args: list[str]) -> Step:
        def step(
            done: Callable[[bool | None], None], line: Callable[[str], None]
        ) -> None:
            def finished(result: commands.Result) -> None:
                if result.message:
                    line(result.message)
                done(None if result.cancelled else result.ok)

            actions.run_root(args, line, finished)

        return step

    def update_page(self) -> Adw.NavigationPage:
        waiting = self.home.has("network")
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
                lambda: self.run_step(
                    _("Finishing the update"),
                    self.root_step(["finish-update"]),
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
                    lambda: self.run_step(
                        _("Preparing the next start"),
                        self.root_step(["next-boot-safe-graphics"]),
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
                    lambda k=name: self.run_step(
                        _("Preparing the next start"),
                        self.root_step(["next-boot-kernel", k]),
                        _("The next start uses this version."),
                        restart=True,
                    ),
                )
            )
        return page(_("Earlier versions of the system"), *children)

    def display_page(self) -> Adw.NavigationPage:
        def reset(
            done: Callable[[bool | None], None], line: Callable[[str], None]
        ) -> None:
            def work() -> None:
                try:
                    actions.reset_display(self.desktop)
                except (OSError, subprocess.SubprocessError) as error:
                    GLib.idle_add(line, str(error))
                    GLib.idle_add(done, False)
                    return
                GLib.idle_add(done, True)

            threading.Thread(target=work, daemon=True).start()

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
                lambda: self.run_step(
                    title,
                    reset,
                    _("The screen returns to the recommended size at the next login."),
                ),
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
