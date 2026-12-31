"""The restore points window. Everything it shows and does goes through
big-btrfs-snapshot, run as root by pkexec except to read the schedule; this
program only draws and asks. Started from a live system, it restores the systems
installed on the computer's disks instead."""

import gettext
import json
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from big_btrfs_snapshot.explain import explanation
from big_btrfs_snapshot.live import disk_text, system_name, system_zone, systems_page
from big_btrfs_snapshot.points import (
    LITTLE,
    NOT_COUNTED,
    cleanup_choices,
    kind,
    space_count,
)
from big_btrfs_snapshot.removal import (
    CleanupDialog,
    RemovalDialog,
    confirm_removal,
    nothing_to_free,
)
from big_btrfs_snapshot.restore import RestoreDialog, restore_notes
from big_btrfs_snapshot.schedule import SettingsPage, schedule_text
from big_btrfs_snapshot.timeline import Timeline
from big_btrfs_snapshot.tool import read_pamac, run, started_live
from big_btrfs_snapshot.widgets import Note, art, label
from big_recovery_kit import commands, interface

_ = gettext.gettext
ngettext = gettext.ngettext


class SnapshotsWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(
            application=app,
            title=_("Restore Points (Snapshots)"),
            default_width=920,
            default_height=820,
        )
        interface.load_style(Path(__file__).with_name("style.css"))
        manager = Adw.StyleManager.get_default()
        manager.connect("notify::dark", lambda *_: self.follow_dark(manager))
        self.follow_dark(manager)
        self.points: list[dict] = []
        self.space = NOT_COUNTED
        self.counting = False
        self.creating = False
        self.reloads = 0
        # The Free up space dialog while it is open.
        self.cleanup: CleanupDialog | None = None
        self.pamac: dict | None = None
        # big-btrfs-snapshot settings: owner, enabled, keep, home and
        # restore_home; empty with settings_error saying why when they cannot
        # be read.
        self.settings: dict = {}
        self.settings_error = ""
        # Settings changed on the settings page, saved when it closes.
        self.changes: dict[str, str] = {}
        self.browsed = False
        # The installed system chosen from a live system; None for this one.
        self.system: dict | None = None
        # The time zone the restore points are shown in: from a live system the
        # installed system's, so the times are the ones its person saw.
        self.zone = GLib.TimeZone.new_local()
        self.body = Adw.Bin(vexpand=True)
        # From a live system: whose restore points these are, never this one's.
        # Above the page rather than among the top bars, which a theme may
        # paint as the header bar: this one stays the warning color.
        self.system_banner = Adw.Banner(
            button_label=_("Choose another"), css_classes=["warning"]
        )
        self.system_banner.connect("button-clicked", lambda *_: self.find_systems())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(self.system_banner)
        page.append(self.body)
        self.view = Adw.ToolbarView(content=page)
        header = Adw.HeaderBar()
        menu = Gio.Menu()
        menu.append(_("About"), "win.about")
        header.pack_end(
            Gtk.MenuButton(
                icon_name="open-menu-symbolic",
                menu_model=menu,
                tooltip_text=_("Main menu"),
            )
        )
        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", lambda *_: self.about_dialog())
        self.add_action(about)
        self.view.add_top_bar(header)
        self.banner = Adw.Banner(button_label=_("Restart now"))
        self.banner.connect("button-clicked", lambda *_: self.restart())
        self.view.add_top_bar(self.banner)
        self.nav = Adw.NavigationView()
        self.nav.add(
            Adw.NavigationPage(title=_("Restore Points (Snapshots)"), child=self.view)
        )
        self.set_content(self.nav)
        self.connect("close-request", self.on_close)
        self.show_loading()
        # The password dialog opens once this window is on screen: opened
        # before, the window manager can put it underneath.
        self.map_handler = self.connect("map", self.on_first_map)

    def on_first_map(self, *_args) -> None:
        self.disconnect(self.map_handler)
        GLib.idle_add(self.reload)

    def follow_dark(self, manager: Adw.StyleManager) -> None:
        if manager.get_dark():
            self.add_css_class("dark")
        else:
            self.remove_css_class("dark")

    def on_close(self, *_args) -> bool:
        if self.changes:
            self.save_settings(lambda: self.close())
            return True
        # A restore point open in a file manager stays mounted until closed;
        # the window waits, since closing it would also stop the unbrowse.
        if not self.browsed:
            return False
        self.browsed = False

        def closed(result: commands.Result) -> None:
            if result.ok:
                self.close()
                return
            # Still in use, or the password was refused: the read-only
            # mounts under /run go at the next start anyway.
            dialog = Adw.AlertDialog(
                heading=_("Close anyway?"),
                body=_(
                    "%s\n\nThe restore point closes by itself when the computer restarts."
                )
                % result.message,
            )
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("close", _("Close anyway"))
            dialog.set_close_response("cancel")

            def answered(_dialog: Adw.AlertDialog, response: str) -> None:
                if response == "close":
                    self.close()
                else:
                    self.browsed = True

            dialog.connect("response", answered)
            dialog.present(self)

        run(["unbrowse"], closed)
        return True

    def show_loading(self) -> None:
        self.body.set_child(
            Adw.StatusPage(child=Adw.Spinner(width_request=32, height_request=32))
        )

    def reload(self) -> None:
        if started_live():
            self.find_systems()
            return
        self.reloads += 1

        # A settings file that cannot be read must not keep a person from the
        # restore points themselves.
        def read(result: commands.Result) -> None:
            self.settings = json.loads(result.out) if result.ok else {}
            self.settings_error = "" if result.ok else result.message
            read_pamac(self.unless_outdated(self.read_points))

        run(["settings"], self.unless_outdated(read), as_root=False)

    def unless_outdated[T](self, show: Callable[[T], None]) -> Callable[[T], None]:
        """Drops an answer that comes after another reload began: it may lack the
        change that reload is for."""
        asked = self.reloads

        def answered(answer: T) -> None:
            if asked == self.reloads:
                show(answer)

        return answered

    def not_available(self, err: str) -> None:
        page = Adw.StatusPage(
            icon_name="dialog-warning-symbolic",
            title=_("Restore points are not available"),
            description=GLib.markup_escape_text(err),
            child=self.try_again_button(),
        )
        self.body.set_child(page)

    def try_again_button(self) -> Gtk.Widget:
        """A refused password, or a disk unlocked since, is answered by
        looking again."""
        button = Gtk.Button(
            label=_("Look again"),
            css_classes=["pill", "suggested-action"],
            halign=Gtk.Align.CENTER,
        )
        button.connect("clicked", lambda *_: self.look_again())
        return button

    def look_again(self) -> None:
        self.show_loading()
        self.reload()

    def find_systems(self) -> None:
        """From a live system: the systems installed on the disks, to choose
        the one to restore."""
        self.system = None
        self.system_banner.set_revealed(False)
        self.show_loading()

        def found(result: commands.Result) -> None:
            if not result.ok:
                self.not_available(result.message)
                return
            systems = json.loads(result.out)
            if not systems:
                self.body.set_child(
                    Adw.StatusPage(
                        icon_name="drive-harddisk-symbolic",
                        title=_("No installed system has restore points"),
                        description=_(
                            "None of the disks of this computer holds a system "
                            "on btrfs with restore points. An encrypted disk "
                            "shows its systems once it is unlocked."
                        ),
                        child=self.try_again_button(),
                    )
                )
                return
            self.body.set_child(systems_page(systems, self.open_system))

        run(["systems", "--json"], found, other_system=True)

    def open_system(self, system: dict) -> None:
        self.system = system
        self.zone = system_zone(system)
        # The installed system's own /home option starts the restore's switch.
        self.settings = {"restore_home": system["restore_home"]}
        self.settings_error = ""
        self.system_banner.set_title(
            # TRANSLATORS: %s is the installed system's computer name.
            _("Restore points of the installed system “%s”, not of this live system")
            % GLib.markup_escape_text(system_name(system))
        )
        self.system_banner.set_revealed(True)
        self.show_points(system["points"])

    def show_points(self, points: list[dict]) -> None:
        self.points = points
        self.space = NOT_COUNTED
        self.build()

    def read_points(self, pamac: dict | None) -> None:
        self.pamac = pamac

        def listed(result: commands.Result) -> None:
            if not result.ok:
                self.not_available(result.message)
                return
            self.show_points(json.loads(result.out))
            if self.points:
                run(["sizes", "--cached"], self.show_kept_count, as_root=False)

        run(["list", "--json"], self.unless_outdated(listed))

    def show_kept_count(self, result: commands.Result) -> None:
        """Shows the last count at once and counts again where it does not
        match the restore points or is a day old: a slow disk takes a while to
        read."""
        fresh = False
        if result.ok:
            try:
                count = json.loads(result.out)
                self.space = space_count(count, self.points)
                age = GLib.get_real_time() // 1_000_000 - count["counted"]
                fresh = self.space.together is not None and age < 24 * 3600
            except ValueError, KeyError, TypeError:
                self.space = NOT_COUNTED  # a damaged count is counted again
        # Two reloads close together both find the count old; one count.
        start = not fresh and not self.counting
        self.counting = self.counting or start
        self.show_space()
        if start:
            run(["sizes", "--json"], self.count_ended)

    def count_ended(self, result: commands.Result) -> None:
        self.counting = False
        if result.ok:
            space = space_count(json.loads(result.out), self.points)
            # A restore point taken or removed during the count: the list is
            # read again, and with it the count just kept.
            if space.together is None:
                self.reload()
                return
            self.space = space
        self.show_space()
        if not result.ok and self.points:
            self.message.say(result.message)

    def show_space(self) -> None:
        """What the last count found, wherever it shows."""
        if self.cleanup:
            self.cleanup.show_space(self.space, self.counting)
        if not self.points:
            return
        self.timeline.show_space(self.space, self.counting)
        self.count_spinner.set_visible(self.counting)
        self.counting_note.set_visible(self.counting)
        together = self.space.together
        alone = sum(self.space.frees.values())
        # One card at a time: the shared space is said once the count ends.
        self.shared_note.set_visible(
            not self.counting
            and together is not None
            and together > alone * 1.1 + LITTLE
        )
        if self.counting:
            # TRANSLATORS: "5 restore points · counting the space…"
            text = _("%s · counting the space…") % self.count_text()
        elif together is None:
            text = self.count_text()
        else:
            # TRANSLATORS: "5 restore points · 11.3 GB", the space they take
            # together.
            text = _("%(points)s · %(size)s") % {
                "points": self.count_text(),
                "size": GLib.format_size(together),
            }
        self.total_label.set_label(text)

    def count_text(self) -> str:
        count = len(self.points)
        return ngettext("%d restore point", "%d restore points", count) % count

    def build(self) -> None:
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=16,
            margin_top=18,
            margin_bottom=28,
            margin_start=24,
            margin_end=24,
        )
        column.append(self.hero())
        pending = next(
            (p for p in self.points if p["in_use"] and kind(p)[0] == "before"), None
        )
        self.banner.set_revealed(pending is not None)
        if pending:
            self.banner.set_title(_("Restart to use the restored system."))
        if not self.points:
            column.append(
                label(
                    _("No restore points yet. Create the first one with “Create now”."),
                    "section-sub",
                )
            )
        else:
            heading = Gtk.Box(margin_top=10, spacing=8)
            heading.append(label(_("Saved restore points"), "section", hexpand=True))
            self.count_spinner = Adw.Spinner(visible=False, valign=Gtk.Align.CENTER)
            heading.append(self.count_spinner)
            self.total_label = label(
                self.count_text(), "section-meta", wrap=False, valign=Gtk.Align.CENTER
            )
            heading.append(self.total_label)
            free_button = Gtk.Button(
                child=Adw.ButtonContent(
                    icon_name="edit-clear-all-symbolic", label=_("Free up space")
                ),
                css_classes=["pill"],
                valign=Gtk.Align.CENTER,
                # Another system frees its space from itself.
                visible=self.system is None,
            )
            free_button.connect("clicked", lambda *_: self.free_space_dialog())
            heading.append(free_button)
            column.append(heading)
            self.counting_note = Note(
                _(
                    "Counting how much space each restore point frees. This can "
                    "take a few minutes."
                )
            )
            column.append(self.counting_note)
            self.shared_note = Note(
                _(
                    "Restore points share files with each other, so the sizes "
                    "below do not add up to the total."
                )
            )
            column.append(self.shared_note)
            self.message = Note()
            column.append(self.message)
            here = self.system is None
            self.timeline = Timeline(
                self.points,
                self.zone,
                self.restore_dialog,
                self.browse if here else None,
                self.confirm_removal if here else None,
            )
            column.append(self.timeline)
        self.body.set_child(
            Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                child=Adw.Clamp(maximum_size=920, child=column),
            )
        )

    def hero(self) -> Gtk.Widget:
        box = Gtk.Box(spacing=22, css_classes=["hero"])
        box.append(art("hero.svg", 96))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8,
            valign=Gtk.Align.CENTER,
            hexpand=True,
        )
        texts.append(
            label(_("Bring the system back to a moment when it worked"), "hero-title")
        )
        summary = Gtk.Box(spacing=8, css_classes=["hero-sub"])
        summary.append(
            Gtk.Image(
                icon_name="view-refresh-symbolic"
                if self.system is None
                else "drive-harddisk-symbolic",
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        summary.append(label(self.schedule_text(), hexpand=True))
        texts.append(summary)
        buttons = Gtk.Box(spacing=10, margin_top=6, homogeneous=True)
        actions = []
        # Restore points of another system are taken and scheduled there; the
        # banner above changes which one.
        if self.system is None:
            self.create_button = Gtk.Button(
                css_classes=["pill", "suggested-action", "create"]
            )
            self.create_button.connect("clicked", lambda *_: self.create_dialog())
            self.show_creating()
            buttons.append(self.create_button)
            actions.append(
                ("emblem-system-symbolic", _("Configure"), self.settings_page)
            )
        actions.append(("help-about-symbolic", _("How it works"), self.explain_page))
        for icon, text, action in actions:
            button = Gtk.Button(
                child=Adw.ButtonContent(icon_name=icon, label=text),
                css_classes=["pill"],
            )
            button.connect("clicked", lambda _b, act=action: act())
            buttons.append(button)
        texts.append(buttons)
        box.append(texts)
        return box

    def schedule_text(self) -> str:
        """What makes restore points by itself; for another system, which one
        it is."""
        if self.system is not None:
            return disk_text(self.system)
        if not self.settings:
            return self.settings_error
        return schedule_text(self.settings["enabled"], self.pamac)

    def explain_page(self) -> None:
        self.push_page(_("How restore points work"), explanation(), 760)

    def fail(self, message: str) -> None:
        interface.show_failure(self, message)

    def changed(self, result: commands.Result) -> None:
        """Shows what a change made. Without the password nothing changed, and
        reading the restore points again would ask for it again."""
        if not (result.ok or result.cancelled):
            self.fail(result.message)
        if result.ran:
            self.reload()

    def create_dialog(self) -> None:
        dialog = Adw.AlertDialog(heading=_("Create a restore point now?"))
        entry = Adw.EntryRow(title=_("Name (optional)"), activates_default=True)
        group = Adw.PreferencesGroup()
        group.add(entry)
        dialog.set_extra_child(group)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("create", _("Create"))
        dialog.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("create")
        dialog.set_focus(entry)

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "create":
                self.create(entry.get_text().strip())

        dialog.connect("response", answered)
        dialog.present(self)

    def create(self, comment: str) -> None:
        self.creating = True
        self.show_creating()
        self.announce(_("Creating…"), Gtk.AccessibleAnnouncementPriority.MEDIUM)
        run(["create", *(["--comment", comment] if comment else [])], self.created)

    def created(self, result: commands.Result) -> None:
        self.creating = False
        if result.ok:
            self.announce(
                _("Restore point created."), Gtk.AccessibleAnnouncementPriority.MEDIUM
            )
        # Otherwise the button is ready again once the new list shows.
        if not result.ran:
            self.show_creating()
            if self.create_button.get_mapped():
                self.create_button.grab_focus()
        self.changed(result)

    def show_creating(self) -> None:
        """What the button to create a restore point says: that it can be
        pressed, or that one is on its way."""
        if self.creating:
            face = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
            face.append(Adw.Spinner())
            # TRANSLATORS: on the button "Create now", while the restore point is
            # being created.
            face.append(Gtk.Label(label=_("Creating…")))
        else:
            face = Adw.ButtonContent(
                icon_name="list-add-symbolic", label=_("Create now")
            )
        self.create_button.set_child(face)
        self.create_button.set_sensitive(not self.creating)

    def restore_dialog(self, point: dict, moment: GLib.DateTime) -> None:
        RestoreDialog(
            point,
            moment,
            # On when the /home option is on, here or in Timeshift; off when the
            # settings could not be read, as the tool does then.
            self.settings.get("restore_home", False),
            None if self.system is None else self.system["device"],
            lambda result: self.restored(point, result),
        ).present(self)

    def restored(self, point: dict, result: commands.Result) -> None:
        notes = restore_notes(result)
        if not result.ok:
            self.fail(notes)
        elif self.system is not None:
            # Nothing on this live system shows that it is pending.
            restart = _(
                "Restart the computer and start it from its disk, "
                "without the live system."
            )
            notes = f"{restart}\n\n{notes}" if notes else restart
        if result.ok and notes:
            interface.show_message(
                self,
                _("Read this before you restart")
                if point["unfinished"]
                else _("Restart to use the restored system."),
                notes,
            )
        # Reading the points again would ask for the password again where it
        # was refused, and always for another system.
        if self.system is None and result.ran:
            self.reload()

    def confirm_removal(self, point: dict, moment: GLib.DateTime) -> None:
        # Since a count of other restore points, removing this one may free more.
        counted = self.space.together is not None
        confirm_removal(
            self,
            moment,
            self.space.frees[point["name"]] if counted else None,
            lambda: self.remove([point["name"]]),
        )

    def remove(self, names: list[str]) -> None:
        RemovalDialog(names, self.reload).start(self)

    def free_space_dialog(self) -> None:
        choices = cleanup_choices(self.points, self.space.with_older)
        if not choices:
            interface.show_message(
                self, _("Nothing to free up now"), nothing_to_free(self.points)
            )
            return
        self.cleanup = CleanupDialog(self.points, choices, self.zone, self.remove)
        self.cleanup.choose(self.space)
        self.cleanup.show_space(self.space, self.counting)
        self.cleanup.connect("closed", self.cleanup_closed)
        self.cleanup.present(self)

    def cleanup_closed(self, _dialog: Adw.Dialog) -> None:
        self.cleanup = None

    def browse(self, point: dict) -> None:
        def opened(result: commands.Result) -> None:
            if result.cancelled:
                return
            if not result.ok:
                self.fail(result.message)
                return
            self.browsed = True
            Gtk.FileLauncher.new(Gio.File.new_for_path(result.out)).launch(
                self, None, None
            )
            if not point["home"]:
                self.message.say(_("This restore point does not include /home."))

        run(["browse", point["name"]], opened)

    def settings_page(self) -> None:
        if not self.settings:
            self.fail(self.settings_error)
            return
        page = self.push_page(
            _("Configure"), SettingsPage(self.settings, self.pamac, self.changes), 920
        )
        page.connect("hidden", lambda *_: self.save_settings(None))

    def push_page(
        self, title: str, content: Gtk.Widget, width: int
    ) -> Adw.NavigationPage:
        """Opens a page over the restore points, with a labeled way back."""
        content.set_margin_top(18)
        content.set_margin_bottom(28)
        content.set_margin_start(24)
        content.set_margin_end(24)
        page = interface.page(
            title,
            Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                child=Adw.Clamp(maximum_size=width, child=content),
            ),
        )
        self.nav.push(page)
        return page

    def save_settings(self, then: Callable[[], None] | None) -> None:
        if not self.changes:
            return
        words = [f"{key}={value}" for key, value in self.changes.items()]
        self.changes.clear()

        def saved(result: commands.Result) -> None:
            if then is None:
                self.changed(result)
            elif result.ok:
                then()
            elif not result.cancelled:
                self.fail(result.message)

        run(["set", *words], saved)

    def about_dialog(self) -> None:
        interface.show_about(
            self,
            _("Restore Points (Snapshots)"),
            "big-btrfs-snapshot",
            _("Bring the system back to how it was at an earlier moment"),
        )

    def restart(self) -> None:
        def answered(result: commands.Result) -> None:
            if not result.ok:
                self.fail(result.message)

        commands.run(["systemctl", "reboot"], answered)
