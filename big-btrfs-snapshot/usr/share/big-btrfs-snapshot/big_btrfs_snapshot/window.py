"""The restore points window. Everything it shows and does goes through
big-btrfs-snapshot, run as root by pkexec except to read the schedule; this
file only draws and asks. Started from a live system, it restores the systems
installed on the computer's disks instead."""

import gettext
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

_ = gettext.gettext
ngettext = gettext.ngettext

CLI = "/usr/bin/big-btrfs-snapshot"
# The tool for another installed system's disk, under a polkit action that asks
# for the password every time.
OTHER_SYSTEM = "/usr/lib/big-btrfs-snapshot/other-system"
HERE = Path(__file__).parent
ART = HERE.parent / "art"
LEVELS = ("boot", "hourly", "daily", "weekly", "monthly")
# Timeshift's words for the replaced system a restore keeps.
BEFORE_RESTORING = "Before restoring '"


def run(
    args: list[str],
    done: Callable[[bool, str, str], None],
    as_root: bool = True,
    other_system: bool = False,
) -> None:
    """Runs big-btrfs-snapshot, as root unless told otherwise, and hands done
    its success and output; with other_system, for another system's disk."""
    if other_system:
        command = ["pkexec", OTHER_SYSTEM, *args]
    elif as_root:
        command = ["pkexec", CLI, *args]
    else:
        command = [CLI, *args]
    process = Gio.Subprocess.new(
        command,
        Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
    )

    def finished(proc: Gio.Subprocess, result: Gio.AsyncResult) -> None:
        try:
            _ok, out, err = proc.communicate_utf8_finish(result)
        except GLib.Error as error:
            # Output that is not UTF-8, such as a damaged settings line quoted
            # in a message.
            done(False, "", error.message)
            return
        message = err.strip().removeprefix("big-btrfs-snapshot: ")
        done(proc.get_successful(), out, message)

    process.communicate_utf8_async(None, None, finished)


def run_steps(
    args: list[str], step: Callable[[dict], None], done: Callable[[bool, str], None]
) -> None:
    """Runs big-btrfs-snapshot as root with --json, hands step each line it
    prints as it comes, then done its success and error message."""
    process = Gio.Subprocess.new(
        ["pkexec", CLI, *args, "--json"],
        Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
    )
    errors = Gio.MemoryOutputStream.new_resizable()
    # Standard output, standard error and the exit, in any order.
    pending = 3

    def one_ended() -> None:
        nonlocal pending
        pending -= 1
        if pending:
            return
        message = bytes(errors.steal_as_bytes().get_data()).decode(errors="replace")
        done(
            process.get_successful(),
            message.strip().removeprefix("big-btrfs-snapshot: "),
        )

    def spliced(stream: Gio.MemoryOutputStream, result: Gio.AsyncResult) -> None:
        try:
            stream.splice_finish(result)
        except GLib.Error:
            pass  # the message is lost; the exit status still tells
        one_ended()

    def read(stream: Gio.DataInputStream, result: Gio.AsyncResult) -> None:
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except GLib.Error:
            line = None
        if line is None:
            one_ended()
            return
        try:
            parsed = json.loads(line)
        except ValueError:
            parsed = None  # a line meant for a person
        if isinstance(parsed, dict):
            step(parsed)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read)

    def exited(proc: Gio.Subprocess, result: Gio.AsyncResult) -> None:
        proc.wait_finish(result)
        one_ended()

    errors.splice_async(
        process.get_stderr_pipe(),
        Gio.OutputStreamSpliceFlags.CLOSE_SOURCE
        | Gio.OutputStreamSpliceFlags.CLOSE_TARGET,
        GLib.PRIORITY_DEFAULT,
        None,
        spliced,
    )
    Gio.DataInputStream.new(process.get_stdout_pipe()).read_line_async(
        GLib.PRIORITY_DEFAULT, None, read
    )
    process.wait_async(None, exited)


def started_live() -> bool:
    """Whether this is the live system: the ISO's boot loader names its
    image on the kernel command line."""
    return "misobasedir=" in Path("/proc/cmdline").read_text()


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


def free_space() -> int:
    """The free space of the running system's disk."""
    info = Gio.File.new_for_path("/").query_filesystem_info("filesystem::free", None)
    return info.get_attribute_uint64("filesystem::free")


def read_pamac(done: Callable[[dict | None], None]) -> None:
    """Pamac's restore point before each update, as its configuration says;
    None where Pamac is missing or has no such setting."""
    try:
        process = Gio.Subprocess.new(
            ["pamac", "config", "--json"],
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE,
        )
    except GLib.Error:
        done(None)
        return

    def finished(proc: Gio.Subprocess, result: Gio.AsyncResult) -> None:
        _ok, out, _err = proc.communicate_utf8_finish(result)
        try:
            config = json.loads(out)["configuration"]
            done(
                {
                    "enabled": config["SnapshotEnabled"] == "true",
                    "keep": int(config["SnapshotMaxCount"]),
                    "days": int(config["SnapshotMaxAgeDays"]),
                }
            )
        except (ValueError, KeyError, TypeError):
            done(None)

    process.communicate_utf8_async(None, None, finished)


def art(name: str, size: int) -> Gtk.Image:
    return Gtk.Image(
        file=str(ART / name),
        pixel_size=size,
        accessible_role=Gtk.AccessibleRole.PRESENTATION,
    )


def label(text: str, *classes: str, **props) -> Gtk.Label:
    props.setdefault("xalign", 0)
    props.setdefault("wrap", True)
    return Gtk.Label(label=text, css_classes=list(classes), **props)


def note(text: str) -> Gtk.Box:
    """A hidden information card above the restore points."""
    card = Gtk.Box(spacing=10, css_classes=["note"], visible=False)
    card.append(
        Gtk.Image(
            icon_name="dialog-information-symbolic",
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
        )
    )
    card.append(label(text, "note-text", hexpand=True))
    return card


# The time zone the restore points are shown in: this system's, or from a live
# system the installed system's, so the times are the ones its person saw.
zone = GLib.TimeZone.new_local()


def local(created: int, where: GLib.TimeZone | None = None) -> GLib.DateTime:
    return GLib.DateTime.new_from_unix_utc(created).to_timezone(where or zone)


def system_zone(system: dict) -> GLib.TimeZone:
    """The installed system's own time zone, else this one's."""
    if system["timezone"]:
        try:
            return GLib.TimeZone.new_identifier(system["timezone"])
        except TypeError:
            pass  # GLib knows no zone of that name: this system's stands in
    return GLib.TimeZone.new_local()


def day_title(moment: GLib.DateTime) -> str:
    today = GLib.DateTime.new_now(moment.get_timezone())
    days = (
        today.get_ymd() != moment.get_ymd(),
        today.add_days(-1).get_ymd() != moment.get_ymd(),
    )
    if not days[0]:
        return _("Today")
    if not days[1]:
        return _("Yesterday")
    # TRANSLATORS: a day heading, strftime format, e.g. "Wednesday, November 25".
    return moment.format(_("%A, %B %-d"))


def when(moment: GLib.DateTime) -> str:
    """The moment as a person says it: today or yesterday with the time, else the date."""
    today = GLib.DateTime.new_now(moment.get_timezone())
    if today.get_ymd() == moment.get_ymd():
        # TRANSLATORS: %s is a time of day.
        return _("today, %s") % moment.format("%H:%M")
    if today.add_days(-1).get_ymd() == moment.get_ymd():
        # TRANSLATORS: %s is a time of day.
        return _("yesterday, %s") % moment.format("%H:%M")
    return date_time(moment)


def date_time(moment: GLib.DateTime) -> str:
    """The date and time alone, for sentences: a translation can then put the
    preposition its language needs before a date."""
    # TRANSLATORS: strftime format for a date and time, e.g. "November 25, 22:05".
    return moment.format(_("%B %-d, %H:%M"))


def date(moment: GLib.DateTime) -> str:
    # TRANSLATORS: strftime format for a date alone, e.g. "November 25".
    return moment.format(_("%B %-d"))


# Below this, removing a restore point is said to free little: the rest of
# what it holds is kept by other points too.
LITTLE = 100 * 1000 * 1000


def newest_whole(order: list[dict]) -> int:
    """Where the newest restore point is that holds a whole system. When none
    does, one that may not start still goes before one without a system."""
    whole = [k for k, point in enumerate(order) if not point["unfinished"]]
    if not whole:
        whole = [k for k, point in enumerate(order) if point["system"]]
    return whole[-1] if whole else len(order) - 1


def cleanup_choices(order: list[dict], with_older: dict[str, int]) -> list[int]:
    """How many of the oldest restore points each cleanup choice removes: all
    before the newest whole one or all but one of those, however little that
    frees, and up to two removing less, each freeing at least 1 GB and 10%
    more than the one before it. Nothing past a point in use."""
    most = newest_whole(order)
    reachable: list[int] = []
    for point in order[:most]:
        frees = with_older.get(point["name"])
        if point["in_use"] or frees is None:
            break
        reachable.append(frees)
    choices: list[int] = []
    freed = 0
    for removed, frees in enumerate(reachable[: most - 2], start=1):
        if frees - freed >= 1000**3 and frees >= freed * 1.1:
            choices.append(removed)
            freed = frees
    choices = choices[-2:]
    for removed in (most - 1, most):
        if 0 < removed <= len(reachable):
            choices.append(removed)
    return choices


def kind(point: dict) -> tuple[str, str]:
    """The kind a restore point is drawn as, and its name."""
    tags = point["tags"]
    if point["pamac"]:
        return "update", _("Before updating")
    if point["comment"].startswith(BEFORE_RESTORING):
        return "before", _("Before restoring")
    if "boot" in tags:
        return "boot", _("At startup")
    for tag, name in (
        ("hourly", _("Hourly")),
        ("daily", _("Daily")),
        ("weekly", _("Weekly")),
        ("monthly", _("Monthly")),
    ):
        if tag in tags:
            return "scheduled", name
    return "manual", _("Created by you")


def detail(point: dict, kind_id: str) -> str:
    """The line under the time, only when it says something the kind does not."""
    if kind_id == "update" and point.get("counts"):
        counts = point["counts"]
        parts = []
        if counts["upgraded"]:
            parts.append(
                ngettext("%d upgraded", "%d upgraded", counts["upgraded"])
                % counts["upgraded"]
            )
        if counts["installed"]:
            parts.append(
                ngettext("%d installed", "%d installed", counts["installed"])
                % counts["installed"]
            )
        if counts["removed"]:
            parts.append(
                ngettext("%d removed", "%d removed", counts["removed"])
                % counts["removed"]
            )
        return " · ".join(parts)
    if kind_id == "before":
        restored = point["comment"].removeprefix(BEFORE_RESTORING).rstrip("'")
        moment = GLib.DateTime.new_from_iso8601(restored.replace(" ", "T"), zone)
        # TRANSLATORS: %s is a date and time, e.g. "November 25, 22:05".
        return _("Undoes going back to %s") % (
            date_time(moment) if moment else restored
        )
    # A point made by hand that the schedule also tagged keeps its name.
    if point["comment"] and kind_id not in ("update", "before"):
        return f"“{point['comment']}”"
    return ""


# Hours between two restore points of each scheduled kind.
EVERY = {"hourly": 1, "daily": 24, "weekly": 7 * 24, "monthly": 30 * 24}


def keep_text(level: str, count: int) -> str:
    """What keeping count restore points of a kind means."""
    values = {"count": count}
    if level == "hourly":
        return (
            ngettext(
                "Keeps %(count)d: back up to %(count)d hour",
                "Keeps %(count)d: back up to %(count)d hours",
                count,
            )
            % values
        )
    if level == "daily":
        return (
            ngettext(
                "Keeps %(count)d: back up to %(count)d day",
                "Keeps %(count)d: back up to %(count)d days",
                count,
            )
            % values
        )
    if level == "weekly":
        return (
            ngettext(
                "Keeps %(count)d: back up to %(count)d week",
                "Keeps %(count)d: back up to %(count)d weeks",
                count,
            )
            % values
        )
    if level == "monthly":
        return (
            ngettext(
                "Keeps %(count)d: back up to %(count)d month",
                "Keeps %(count)d: back up to %(count)d months",
                count,
            )
            % values
        )
    return (
        ngettext("Keeps the last %d startup", "Keeps the last %d startups", count)
        % count
    )


def reach_text(enabled: dict[str, bool], keep: dict[str, int]) -> str:
    """How far back the schedule reaches, from the kind that reaches furthest."""
    reaching = [level for level in EVERY if enabled[level]]
    if not reaching:
        if enabled["boot"]:
            return (
                ngettext(
                    "You can go back up to %d startup",
                    "You can go back up to %d startups",
                    keep["boot"],
                )
                % keep["boot"]
            )
        return _("No restore points on a schedule")
    level = max(reaching, key=lambda lv: EVERY[lv] * keep[lv])
    count = keep[level]
    if level == "hourly":
        return (
            ngettext(
                "You can go back up to %d hour", "You can go back up to %d hours", count
            )
            % count
        )
    if level == "daily":
        return (
            ngettext(
                "You can go back up to %d day", "You can go back up to %d days", count
            )
            % count
        )
    if level == "weekly":
        return (
            ngettext(
                "You can go back up to %d week", "You can go back up to %d weeks", count
            )
            % count
        )
    return (
        ngettext(
            "You can go back up to %d month", "You can go back up to %d months", count
        )
        % count
    )


class SnapshotsWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(
            application=app,
            title=_("Restore Points (Snapshots)"),
            default_width=920,
            default_height=820,
        )
        provider = Gtk.CssProvider()
        provider.load_from_path(str(HERE / "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        manager = Adw.StyleManager.get_default()
        manager.connect("notify::dark", lambda *_: self.follow_dark(manager))
        self.follow_dark(manager)
        self.points: list[dict] = []
        self.sizes: dict[str, int | None] = {}
        # What removing every restore point frees; None where it was not counted.
        self.together: int | None = None
        # A count runs as root for minutes and holds the tool's lock meanwhile.
        self.counting = False
        # The sizes shown come from a count of other restore points.
        self.stale = False
        # Quotas another program keeps: only each point alone is counted.
        self.others_quotas = False
        # What removing each restore point and all older ones frees.
        self.with_older: dict[str, int] = {}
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
        self.toasts = Adw.ToastOverlay(vexpand=True)
        # From a live system: whose restore points these are, never this one's.
        # Above the page rather than among the top bars, which a theme may
        # paint as the header bar: this one stays the warning color.
        self.system_banner = Adw.Banner(
            button_label=_("Choose another"), css_classes=["warning"]
        )
        self.system_banner.connect("button-clicked", lambda *_: self.find_systems())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(self.system_banner)
        page.append(self.toasts)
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

        def closed(ok: bool, _out: str, err: str) -> None:
            if ok:
                self.close()
                return
            # Still in use, or the password was refused: the read-only
            # mounts under /run go at the next start anyway.
            dialog = Adw.AlertDialog(
                heading=_("Close anyway?"),
                body=_(
                    "%s\n\nThe restore point closes by itself when the computer restarts."
                )
                % err,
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
        self.toasts.set_child(
            Adw.StatusPage(child=Adw.Spinner(width_request=32, height_request=32))
        )

    def reload(self) -> None:
        if started_live():
            self.find_systems()
            return

        # A settings file that cannot be read must not keep a person from the
        # restore points themselves.
        def read(ok: bool, out: str, err: str) -> None:
            self.settings = json.loads(out) if ok else {}
            self.settings_error = "" if ok else err
            read_pamac(self.read_points)

        run(["settings"], read, as_root=False)

    def not_available(self, err: str) -> None:
        page = Adw.StatusPage(
            icon_name="dialog-warning-symbolic",
            title=_("Restore points are not available"),
            description=err,
        )
        if started_live():
            page.set_child(self.try_again_button())
        self.toasts.set_child(page)

    def try_again_button(self) -> Gtk.Widget:
        """Back to the systems on the disks: from the live system a refused
        password or a disk unlocked since is answered by looking again."""
        button = Gtk.Button(
            label=_("Look again"),
            css_classes=["pill", "suggested-action"],
            halign=Gtk.Align.CENTER,
        )
        button.connect("clicked", lambda *_: self.find_systems())
        return button

    def find_systems(self) -> None:
        """From a live system: the systems installed on the disks, to choose
        the one to restore."""
        self.system = None
        self.system_banner.set_revealed(False)
        self.show_loading()

        def found(ok: bool, out: str, err: str) -> None:
            if not ok:
                self.not_available(err)
                return
            systems = json.loads(out)
            if not systems:
                self.toasts.set_child(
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
            self.choose_system(systems)

        run(["systems", "--json"], found, other_system=True)

    def choose_system(self, systems: list[dict]) -> None:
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
            column.append(self.system_card(system))
        self.toasts.set_child(
            Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                child=Adw.Clamp(maximum_size=680, child=column),
            )
        )

    def system_card(self, system: dict) -> Gtk.Widget:
        """One installed system, in words a person recognizes: the computer's
        name, the disk it is on and its newest restore point."""
        count = len(system["points"])
        newest = local(
            max(point["created"] for point in system["points"]), system_zone(system)
        )
        card = Gtk.Box(spacing=18)
        card.append(art("hero.svg", 64))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        # Text from another disk, so plain text, never markup.
        texts.append(label(system_name(system), "system-name", use_markup=False))
        texts.append(label(disk_text(system), "system-text", use_markup=False))
        texts.append(
            label(
                # TRANSLATORS: "10 restore points · newest today, 16:00".
                _("%(count)s · newest %(when)s")
                % {
                    "count": ngettext("%d restore point", "%d restore points", count)
                    % count,
                    "when": when(newest),
                },
                "system-text",
            )
        )
        card.append(texts)
        card.append(
            Gtk.Image(
                icon_name="go-next-symbolic",
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        button = Gtk.Button(child=card, css_classes=["system-card"])
        button.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [
                " ".join(
                    child.get_label()
                    for child in (
                        texts.get_first_child(),
                        texts.get_first_child().get_next_sibling(),
                        texts.get_last_child(),
                    )
                )
            ],
        )
        button.connect("clicked", lambda *_: self.open_system(system))
        return button

    def open_system(self, system: dict) -> None:
        global zone
        self.system = system
        zone = system_zone(system)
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
        self.sizes = {}
        self.with_older = {}
        self.together = None
        self.stale = False
        self.others_quotas = False
        self.build()

    def read_points(self, pamac: dict | None) -> None:
        self.pamac = pamac

        def listed(ok: bool, out: str, err: str) -> None:
            if not ok:
                self.not_available(err)
                return
            self.show_points(json.loads(out))
            if self.counting:
                self.show_counting()
            elif self.points:
                run(["sizes", "--cached"], self.cached, as_root=False)

        run(["list", "--json"], listed)

    def cached(self, ok: bool, out: str, _err: str) -> None:
        """Shows the last count at once and counts again where it does not
        match the restore points or is a day old: a scan of a large disk takes
        minutes."""
        try:
            count = json.loads(out) if ok else None
            counted = [point["name"] for point in count["points"]] if count else []
            fresh = (
                count is not None
                and counted == [point["name"] for point in self.points]
                # A count whose groups failed is tried again; under quotas
                # someone else keeps they are never counted.
                and (
                    count.get("others_quotas")
                    or all(
                        point.get("with_older") is not None for point in count["points"]
                    )
                )
                and GLib.get_real_time() // 1_000_000 - count["counted"] < 24 * 3600
            )
            if count:
                self.show_sizes(count)
        except (ValueError, KeyError, TypeError):
            fresh = False  # a damaged count is counted again
        if fresh:
            return
        # Two reloads close together both find the cache stale; one count.
        if self.counting:
            self.show_counting()
            return
        self.counting = True
        self.show_counting()
        run(["sizes", "--json"], self.sized)

    def show_row_sizes(self) -> None:
        """Each row's size, dimmed while it is counted again, or a spinner
        where it was never counted, and its Remove, off while a count holds
        the lock a removal needs; in place, since rebuilding the list would
        drop a click on its way."""
        for name, (size, waiting, remove) in self.size_labels.items():
            if remove:
                remove.set_sensitive(not self.counting)
                remove.set_tooltip_text(
                    _("Available once the space is counted")
                    if self.counting
                    else _("Remove")
                )
            frees = self.sizes.get(name)
            if frees is not None:
                size.set_label(GLib.format_size(frees))
            size.set_visible(frees is not None)
            waiting.set_visible(frees is None and self.counting)
            if self.counting or self.stale:
                size.add_css_class("stale")
            else:
                size.remove_css_class("stale")

    def show_counting(self) -> None:
        self.show_row_sizes()
        if self.points:
            self.count_spinner.set_visible(True)
            self.counting_note.set_visible(True)
            # One card at a time: the shared space is said once the count ends.
            self.shared_label.set_visible(False)
            self.free_button.set_sensitive(False)
            self.free_button.set_tooltip_text(_("Available once the space is counted"))
            self.total_label.set_label(
                # TRANSLATORS: "5 restore points · counting the space…"
                _("%s · counting the space…") % self.count_text()
            )

    def sized(self, ok: bool, out: str, err: str) -> None:
        self.counting = False
        if ok:
            count = json.loads(out)
            # A restore point taken or removed during the count: the list is
            # read again, and with it the count just kept.
            if [point["name"] for point in count["points"]] != [
                point["name"] for point in self.points
            ]:
                self.reload()
                return
            self.show_sizes(count)
            return
        if self.points:
            self.show_row_sizes()
            self.count_spinner.set_visible(False)
            self.counting_note.set_visible(False)
            self.show_free_button()
            self.total_label.set_label(self.count_text())
        self.toasts.add_toast(Adw.Toast(title=err, timeout=0))

    def show_sizes(self, count: dict) -> None:
        self.sizes = {point["name"]: point["frees"] for point in count["points"]}
        # Shared space is counted for the whole set: a count of other restore
        # points says nothing of it, only of each point alone, dimmed.
        self.stale = [point["name"] for point in count["points"]] != [
            point["name"] for point in self.points
        ]
        self.with_older = (
            {}
            if self.stale
            else {
                point["name"]: point["with_older"]
                for point in count["points"]
                if point.get("with_older") is not None
            }
        )
        self.together = None if self.stale else count["together"]
        self.others_quotas = bool(count.get("others_quotas"))
        self.show_row_sizes()
        if not self.points:
            return
        self.count_spinner.set_visible(self.counting)
        self.counting_note.set_visible(self.counting)
        self.show_free_button()
        alone = sum(frees for frees in self.sizes.values() if frees)
        self.shared_label.set_visible(
            not self.counting
            and self.together is not None
            and self.together > alone * 1.1 + LITTLE
        )
        if self.together is None:
            self.total_label.set_label(self.count_text())
            return
        self.total_label.set_label(
            # TRANSLATORS: "5 restore points · 11.3 GB", the space they take
            # together.
            _("%(points)s · %(size)s")
            % {"points": self.count_text(), "size": GLib.format_size(self.together)}
        )

    def show_free_button(self) -> None:
        """Free up space opens whenever no count runs."""
        self.free_button.set_sensitive(not self.counting)
        self.free_button.set_tooltip_text(None)

    def count_text(self) -> str:
        count = len(self.points)
        return ngettext("%d restore point", "%d restore points", count) % count

    def build(self) -> None:
        self.size_labels: dict[
            str, tuple[Gtk.Label, Adw.Spinner, Gtk.Button | None]
        ] = {}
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
            self.free_button = Gtk.Button(
                child=Adw.ButtonContent(
                    icon_name="edit-clear-all-symbolic", label=_("Free up space")
                ),
                css_classes=["pill"],
                valign=Gtk.Align.CENTER,
                sensitive=False,
                # Another system frees its space from itself.
                visible=self.system is None,
            )
            self.free_button.connect("clicked", lambda *_: self.free_space_dialog())
            heading.append(self.free_button)
            column.append(heading)
            self.counting_note = note(
                _(
                    "Counting how much space each restore point frees. This can "
                    "take a few minutes."
                )
            )
            column.append(self.counting_note)
            self.shared_label = note(
                _(
                    "Restore points share files with each other, so the sizes "
                    "below do not add up to the total."
                )
            )
            column.append(self.shared_label)
            column.append(self.timeline())
        self.toasts.set_child(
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
                icon_name="emblem-synchronizing-symbolic"
                if self.system is None
                else "drive-harddisk-symbolic",
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        summary.append(label(self.schedule_text(), hexpand=True))
        texts.append(summary)
        buttons = Gtk.Box(spacing=10, margin_top=6, homogeneous=True)
        if self.system is None:
            actions = (
                (
                    "list-add-symbolic",
                    _("Create now"),
                    ["pill", "suggested-action"],
                    self.create_dialog,
                ),
                (
                    "emblem-system-symbolic",
                    _("Configure"),
                    ["pill"],
                    self.settings_page,
                ),
            )
        else:
            # Restore points are taken and scheduled by the installed system;
            # the banner above changes which one.
            actions = ()
        for icon, text, css, action in (
            *actions,
            ("help-about-symbolic", _("How it works"), ["pill"], self.explain_page),
        ):
            button = Gtk.Button(
                child=Adw.ButtonContent(icon_name=icon, label=text), css_classes=css
            )
            button.connect("clicked", lambda _b, act=action: act())
            buttons.append(button)
        texts.append(buttons)
        box.append(texts)
        return box

    def schedule_text(self) -> str:
        """What makes restore points by itself, in one sentence; for another
        system, which one it is."""
        if self.system is not None:
            return disk_text(self.system)
        if not self.settings:
            return self.settings_error
        enabled = self.settings["enabled"]
        names = {
            "boot": _("at startup"),
            "hourly": _("every hour"),
            "daily": _("every day"),
            "weekly": _("every week"),
            "monthly": _("every month"),
        }
        parts = [names[level] for level in LEVELS if enabled[level]]
        if self.pamac and self.pamac["enabled"]:
            parts.append(_("before every update"))
        if not parts:
            return _("No restore points are made by themselves")
        # TRANSLATORS: %s lists when, e.g. "every day, before every update".
        return _("Automatic: %s") % ", ".join(parts)

    def explain_page(self) -> None:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        top = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER
        )
        top.append(art("hero.svg", 88))
        top.append(
            label(
                _(
                    "A restore point is a photo of the system: the programs, the "
                    "updates and the settings of one moment."
                ),
                "help-lead",
                xalign=0.5,
                justify=Gtk.Justification.CENTER,
                max_width_chars=58,
            )
        )
        body.append(top)

        body.append(label(_("How to use them"), "group-title", margin_top=4))
        steps = Gtk.Box(spacing=12, homogeneous=True)
        for number, icon, title, text in (
            (
                1,
                "update.svg",
                _("Made by themselves"),
                _(
                    "Before every update and at the times you choose. Or with "
                    "“Create now”."
                ),
            ),
            (
                2,
                "problem.svg",
                _("Something went wrong?"),
                _(
                    "For example after an update: choose a moment when the "
                    "computer worked."
                ),
            ),
            (
                3,
                "before.svg",
                _("Restore and restart"),
                _(
                    "Click “Restore” and restart. The system as it is now becomes "
                    "a restore point, so you can undo it."
                ),
            ),
        ):
            card = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["step"]
            )
            head = Gtk.Box()
            head.append(art(icon, 40))
            head.append(Gtk.Box(hexpand=True))
            head.append(
                Gtk.Label(
                    label=str(number),
                    css_classes=["step-number"],
                    valign=Gtk.Align.START,
                )
            )
            card.append(head)
            card.append(label(title, "step-title"))
            card.append(label(text, "step-text"))
            steps.append(card)
        body.append(steps)

        body.append(label(_("Good to know"), "group-title", margin_top=4))
        facts = Gtk.ListBox(
            css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE
        )
        for icon, title, text in (
            (
                "space.svg",
                _("Takes little space"),
                _(
                    "It is ready in a second, because it keeps only what changes "
                    "afterwards. If an update replaces 500 MB of programs, the "
                    "restore point keeps those old 500 MB, not the whole system."
                ),
            ),
            (
                "boot.svg",
                _("If the system does not start"),
                _(
                    "Restore points also appear in the menu shown when the "
                    "computer turns on."
                ),
            ),
            (
                "files.svg",
                _("Your files"),
                _(
                    "Documents, photos and downloads (/home) go back too when the "
                    "restore point includes them and “Include my files (/home)” is "
                    "on; the restore window lets you change that each time. If they "
                    "go back, the files as they are now are kept in a restore point."
                ),
            ),
        ):
            row = Adw.ActionRow(title=title, subtitle=text, activatable=False)
            image = art(icon, 36)
            image.set_valign(Gtk.Align.CENTER)
            row.add_prefix(image)
            facts.append(row)
        body.append(facts)

        callout = Gtk.Box(spacing=14, css_classes=["callout"], margin_top=4)
        callout.append(
            Gtk.Image(
                icon_name="dialog-warning-symbolic",
                pixel_size=24,
                valign=Gtk.Align.START,
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.append(label(_("Not a copy on another disk"), "callout-title"))
        texts.append(
            label(
                _(
                    "Restore points are on the same disk as the system: if the "
                    "disk breaks, they are lost with it. Keep copies of important "
                    "files on another disk."
                ),
                "callout-text",
            )
        )
        callout.append(texts)
        body.append(callout)
        self.push_page(_("How restore points work"), body, 760)

    def timeline(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        ordered = self.points[::-1]  # newest first
        heading = None
        for index, point in enumerate(ordered):
            moment = local(point["created"])
            title = day_title(moment)
            if title != heading:
                heading = title
                row = Gtk.Box(spacing=12)
                # Not expanding: the heading takes the width, the rail keeps 24 px,
                # and the window's spare height stays below the list.
                line = Gtk.Box(width_request=24, hexpand=False, vexpand=False)
                if index:
                    line.append(
                        Gtk.Box(
                            css_classes=["rail-line"],
                            vexpand=True,
                            hexpand=True,
                            halign=Gtk.Align.CENTER,
                        )
                    )
                row.append(line)
                row.append(
                    label(
                        title,
                        "day",
                        margin_top=8,
                        margin_bottom=4,
                        hexpand=True,
                    )
                )
                box.append(row)
            box.append(
                self.point_row(point, moment, index == 0, index == len(ordered) - 1)
            )
        return box

    def point_row(
        self, point: dict, moment: GLib.DateTime, first: bool, last: bool
    ) -> Gtk.Widget:
        kind_id, kind_name = kind(point)
        # Both segments expand, so the node stays level with the card's middle;
        # the rail itself does not, or the rows would share the spare height.
        rail = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, width_request=24, vexpand=False
        )
        rail.append(
            Gtk.Box(
                css_classes=[] if first else ["rail-line"],
                vexpand=True,
                halign=Gtk.Align.CENTER,
            )
        )
        rail.append(
            Gtk.Box(css_classes=["rail-node", kind_id], halign=Gtk.Align.CENTER)
        )
        rail.append(
            Gtk.Box(
                css_classes=[] if last else ["rail-line"],
                vexpand=True,
                halign=Gtk.Align.CENTER,
            )
        )
        card = Gtk.Box(
            spacing=14,
            css_classes=["point"],
            hexpand=True,
            margin_top=3,
            margin_bottom=3,
        )
        card.append(art(f"{kind_id}.svg", 40))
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
        text = detail(point, kind_id)
        if text:
            texts.append(label(text, "point-text"))
        chips = []
        if point["home"]:
            chips.append((_("With /home"), "chip"))
        if point["in_use"]:
            chips.append((_("In use until restart"), "chip live"))
        if chips:
            chip_box = Gtk.Box(spacing=6, margin_top=4)
            for chip, css in chips:
                chip_box.append(Gtk.Label(label=chip, css_classes=css.split()))
            texts.append(chip_box)
        card.append(texts)
        frees = self.sizes.get(point["name"])
        size = label(
            GLib.format_size(frees or 0), "size", wrap=False, valign=Gtk.Align.CENTER
        )
        size.set_tooltip_text(_("The space only this restore point takes"))
        size.set_visible(frees is not None)
        card.append(size)
        waiting = Adw.Spinner(
            width_request=16,
            height_request=16,
            valign=Gtk.Align.CENTER,
            visible=False,
            tooltip_text=_("Counting the space…"),
        )
        waiting.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Counting the space…")]
        )
        card.append(waiting)
        files = Gtk.Button(
            icon_name="folder-open-symbolic",
            css_classes=["flat", "circular"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("See files"),
        )
        files.update_property([Gtk.AccessibleProperty.LABEL], [_("See files")])
        files.connect("clicked", lambda *_: self.browse(point))
        if self.system is None:
            card.append(files)
        remove = Gtk.Button(
            icon_name="user-trash-symbolic",
            css_classes=["flat", "circular", "remove"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Remove"),
            sensitive=not point["in_use"],
        )
        remove.update_property([Gtk.AccessibleProperty.LABEL], [_("Remove")])
        remove.connect("clicked", lambda *_: self.delete_dialog(point, moment))
        if self.system is None:
            card.append(remove)
        self.size_labels[point["name"]] = (
            size,
            waiting,
            None if point["in_use"] else remove,
        )
        restore = Gtk.Button(
            label=_("Restore"), css_classes=["restore"], valign=Gtk.Align.CENTER
        )
        restore.connect("clicked", lambda *_: self.restore_dialog(point, moment))
        card.append(restore)
        row = Gtk.Box(spacing=12)
        row.append(rail)
        row.append(card)
        return row

    def fail(self, err: str) -> None:
        dialog = Adw.AlertDialog(heading=_("It did not work"), body=err)
        dialog.add_response("close", _("Close"))
        dialog.present(self)

    def done_reload(self, ok: bool, _out: str, err: str) -> None:
        if not ok:
            self.fail(err)
        self.reload()

    def create_dialog(self) -> None:
        dialog = Adw.AlertDialog(heading=_("Create a restore point now?"))
        entry = Adw.EntryRow(title=_("Name (optional)"))
        group = Adw.PreferencesGroup()
        group.add(entry)
        dialog.set_extra_child(group)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("create", _("Create"))
        dialog.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "create":
                comment = entry.get_text().strip()
                run(
                    ["create", *(["--comment", comment] if comment else [])],
                    self.done_reload,
                )

        dialog.connect("response", answered)
        dialog.present(self)

    def restore_dialog(self, point: dict, moment: GLib.DateTime) -> None:
        dialog = Adw.Dialog(content_width=560)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_start=28,
            margin_end=28,
            margin_bottom=24,
        )
        picture = Gtk.Picture.new_for_filename(str(ART / "restore-dialog.svg"))
        # At its intrinsic 260x118: shrinkable, it would ask the dialog's whole width.
        picture.set_can_shrink(False)
        picture.set_valign(Gtk.Align.START)
        picture.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
        names = Gtk.Box(homogeneous=True, valign=Gtk.Align.START, margin_top=120)
        # The picture is not mirrored for right-to-left languages, so its names stay
        # in the same order under it.
        names.set_direction(Gtk.TextDirection.LTR)
        # The first letter in capitals; str.capitalize would lower the others.
        moment_text = when(moment)
        moment_text = moment_text[:1].upper() + moment_text[1:]
        # Translated dates can be longer than the picture's half: they wrap.
        names.append(
            label(
                moment_text, "art-label", xalign=0.5, justify=Gtk.Justification.CENTER
            )
        )
        names.append(
            label(_("Now"), "art-label", xalign=0.5, justify=Gtk.Justification.CENTER)
        )
        overlay = Gtk.Overlay(child=picture)
        overlay.add_overlay(names)
        overlay.set_measure_overlay(names, True)
        body.append(
            Adw.Clamp(maximum_size=260, tightening_threshold=260, child=overlay)
        )
        body.append(
            label(
                # TRANSLATORS: %s is a date and time, e.g. "November 25, 22:05".
                _("Go back to %s?") % date_time(moment),
                "dialog-title",
                xalign=0.5,
                justify=Gtk.Justification.CENTER,
            )
        )
        facts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER
        )
        for icon, text in (
            ("object-select-symbolic", _("System and programs go back to that moment")),
            ("document-save-symbolic", _("The system as it is now is kept")),
            ("system-reboot-symbolic", _("It takes effect after a restart")),
        ):
            row = Gtk.Box(spacing=10, css_classes=["fact"])
            row.append(Gtk.Image(icon_name=icon))
            row.append(label(text))
            facts.append(row)
        body.append(facts)
        # On when the /home option is on, here or in Timeshift; off when the
        # settings could not be read, as the tool does then.
        home = Gtk.Switch(
            valign=Gtk.Align.CENTER, active=self.settings.get("restore_home", False)
        )
        if point["home"]:
            choice = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=4,
                css_classes=["home-choice"],
            )
            top = Gtk.Box(spacing=10)
            top.append(
                label(
                    _("Also bring back my files"),
                    hexpand=True,
                    valign=Gtk.Align.CENTER,
                )
            )
            top.append(home)
            home.update_property(
                [Gtk.AccessibleProperty.LABEL], [_("Also bring back my files")]
            )
            choice.append(top)
            kept = label(
                _("The files as they are now are kept in a restore point"),
                "point-text",
            )
            # True only while /home is going back.
            home.bind_property(
                "active", kept, "visible", GObject.BindingFlags.SYNC_CREATE
            )
            choice.append(kept)
            body.append(choice)
        buttons = Gtk.Box(spacing=12, homogeneous=True, margin_top=8)
        cancel = Gtk.Button(label=_("Cancel"), css_classes=["pill"])
        cancel.connect("clicked", lambda *_: dialog.close())
        go = Gtk.Button(label=_("Apply"), css_classes=["pill", "suggested-action"])
        buttons.append(cancel)
        buttons.append(go)
        body.append(buttons)

        def start(*_args) -> None:
            go.set_sensitive(False)
            cancel.set_sensitive(False)
            go.set_child(Adw.Spinner())

            def restored(ok: bool, out: str, err: str) -> None:
                dialog.close()
                # The restore hooks print what they left to do on stdout, in
                # lines named for their package; stderr is the tool's own.
                notes = "\n\n".join(
                    [
                        *(
                            line
                            for line in out.splitlines()
                            if line.startswith("grub-btrfs-timeshift: ")
                        ),
                        *(
                            line.removeprefix("big-btrfs-snapshot: ")
                            for line in err.splitlines()
                        ),
                    ]
                )
                if not ok:
                    self.fail(notes)
                    # Reading another system's points again would ask for the
                    # password again, so its list stays as it was read.
                    if self.system is None:
                        self.reload()
                    return
                if self.system is not None:
                    # Nothing on this live system shows that it is pending.
                    notes = "\n\n".join(
                        [
                            _(
                                "Restart the computer and start it from its disk, "
                                "without the live system."
                            ),
                            *([notes] if notes else []),
                        ]
                    )
                if notes:
                    left = Adw.AlertDialog(
                        heading=_("Read this before you restart")
                        if point["unfinished"]
                        else _("Restart to use the restored system."),
                        body=notes,
                    )
                    left.add_response("close", _("Close"))
                    left.present(self)
                if self.system is None:
                    self.reload()

            home_option = []
            if point["home"]:
                home_option = ["--home" if home.get_active() else "--no-home"]
            device = [] if self.system is None else ["--device", self.system["device"]]
            run(
                ["restore", point["name"], *home_option, *device],
                restored,
                other_system=self.system is not None,
            )

        go.connect("clicked", start)
        view.set_content(
            Gtk.ScrolledWindow(
                child=body,
                propagate_natural_height=True,
                hscrollbar_policy=Gtk.PolicyType.NEVER,
            )
        )
        dialog.set_child(view)
        dialog.present(self)

    def delete_dialog(self, point: dict, moment: GLib.DateTime) -> None:
        dialog = Adw.AlertDialog(
            # TRANSLATORS: %s is a date and time, e.g. "November 25, 22:05".
            heading=_("Remove the restore point of %s?") % date_time(moment)
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        frees = self.sizes.get(point["name"])
        if frees is not None:
            space = Gtk.Box(spacing=12, css_classes=["info"])
            space.append(art("space.svg", 40))
            space.append(
                label(
                    _("Frees %s") % GLib.format_size(frees)
                    if frees >= LITTLE
                    else _("Frees little"),
                    "big-number",
                    wrap=False,
                    valign=Gtk.Align.CENTER,
                )
            )
            box.append(space)
            if frees < LITTLE:
                box.append(
                    label(
                        _("Other restore points keep the same files."),
                        "point-text",
                        xalign=0.5,
                    )
                )
        box.append(label(_("This cannot be undone."), "point-text", xalign=0.5))
        dialog.set_extra_child(box)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("delete", _("Remove"))
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "delete":
                self.removal_dialog([point["name"]])

        dialog.connect("response", answered)
        dialog.present(self)

    def removal_dialog(self, names: list[str]) -> None:
        """Removes the restore points `names`, showing each step: the
        removal, the boot menu, and the space btrfs frees after it."""
        before = free_space()
        count = len(names)
        dialog = Adw.Dialog(
            title=_("Removing restore points"), content_width=520, can_close=False
        )
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_top=6,
            margin_bottom=24,
            margin_start=28,
            margin_end=28,
        )
        steps: dict[str, tuple[Gtk.Stack, Gtk.Label, Gtk.Label]] = {}
        for key, text in (
            (
                "remove",
                ngettext(
                    "Removing %d restore point", "Removing %d restore points", count
                )
                % count,
            ),
            ("boot-menu", _("Updating the boot menu")),
            ("freeing", _("Freeing the space on the disk")),
        ):
            state = Gtk.Stack(valign=Gtk.Align.START, margin_top=2)
            state.add_named(Gtk.Box(width_request=20, height_request=20), "waiting")
            state.add_named(Adw.Spinner(width_request=20, height_request=20), "busy")
            state.add_named(
                Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"]),
                "done",
            )
            state.add_named(
                Gtk.Image(icon_name="dialog-error-symbolic", css_classes=["error"]),
                "failed",
            )
            title = label(text, "step-title", "dim-label")
            note = label("", "step-text", visible=False)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            texts.append(title)
            texts.append(note)
            row = Gtk.Box(spacing=12)
            row.append(state)
            row.append(texts)
            column.append(row)
            steps[key] = (state, title, note)
        outcome = label("", "freed-number", visible=False, margin_top=6)
        problem = label("", "note-text", "error", visible=False)
        hint = label(
            _("You can close this: the disk goes on freeing the space."),
            "step-text",
            visible=False,
            margin_top=6,
        )
        column.append(hint)
        column.append(outcome)
        column.append(problem)
        close = Gtk.Button(
            label=_("Close"),
            css_classes=["pill", "suggested-action"],
            sensitive=False,
            margin_bottom=20,
            margin_start=28,
            margin_end=28,
        )
        close.connect("clicked", lambda *_: dialog.close())
        current = {"key": "", "removed": 0, "ticking": False, "closed": False}
        dialog.connect("closed", lambda *_: current.update(closed=True))

        def begin(key: str) -> None:
            if current["key"]:
                end(current["key"])
            current["key"] = key
            state, title, _note = steps[key]
            state.set_visible_child_name("busy")
            title.remove_css_class("dim-label")

        def end(key: str) -> None:
            # A restore point that stays (in use) is said once the run ends.
            stayed = key == "remove" and current["removed"] < count
            steps[key][0].set_visible_child_name("failed" if stayed else "done")

        def show_freed() -> bool:
            if current["key"] != "freeing" or current["closed"]:
                current["ticking"] = False
                return GLib.SOURCE_REMOVE
            # The space shows as free at each btrfs commit, so it grows in steps.
            freed = free_space() - before
            note = steps["freeing"][2]
            # TRANSLATORS: "12.3 GB freed so far", while btrfs frees it.
            note.set_label(_("%s freed so far") % GLib.format_size(max(0, freed)))
            note.set_visible(freed > 0)
            return GLib.SOURCE_CONTINUE

        def step(line: dict) -> None:
            if "removed" in line:
                current["removed"] += 1
                note = steps["remove"][2]
                note.set_label(
                    # TRANSLATORS: "3 of 8" restore points removed.
                    _("%(done)d of %(all)d")
                    % {"done": current["removed"], "all": count}
                )
                note.set_visible(count > 1)
            elif line.get("step") in steps:
                begin(line["step"])
                if line["step"] == "freeing" and not current["ticking"]:
                    current["ticking"] = True
                    show_freed()
                    GLib.timeout_add_seconds(1, show_freed)
                    # The restore points are gone and the menu is right; on a
                    # large disk btrfs may take minutes more to free the space.
                    hint.set_visible(True)
                    dialog.set_can_close(True)
                    close.set_sensitive(True)
                    self.reload()

        def finished(ok: bool, err: str) -> None:
            if current["key"]:
                end(current["key"])
            current["key"] = ""
            freed = free_space() - before
            hint.set_visible(False)
            steps["freeing"][2].set_visible(False)
            # A step that did not work warns without failing the removal.
            problem.set_label(err)
            problem.set_visible(bool(err))
            if ok:
                dialog.set_title(_("Restore points removed"))
                # TRANSLATORS: "98.4 GB freed", once the removal ended.
                outcome.set_label(_("%s freed") % GLib.format_size(max(0, freed)))
                outcome.set_visible(freed > 0)
            else:
                dialog.set_title(_("It did not work"))
            dialog.set_can_close(True)
            close.set_sensitive(True)
            close.grab_focus()
            self.reload()

        begin("remove")
        view = Adw.ToolbarView(content=column)
        view.add_top_bar(Adw.HeaderBar(show_end_title_buttons=False))
        view.add_bottom_bar(close)
        dialog.set_child(view)
        dialog.present(self)
        run_steps(["delete", *names], step, finished)

    def free_space_dialog(self) -> None:
        # Oldest first, the order the count grouped them in.
        order = self.points
        choices = cleanup_choices(order, self.with_older)
        if not choices:
            most = newest_whole(order)
            if len(order) < 2:
                body = _("Only the newest restore point is left, and it always stays.")
            elif most < 1:
                body = _(
                    "The oldest restore point stays: the newer ones may not start."
                )
            elif self.others_quotas:
                body = _(
                    "Another program keeps quotas on this disk, so what removing "
                    "several restore points frees is not counted."
                )
            elif any(point["in_use"] for point in order[:most]):
                body = _("The older restore points are in use until the next restart.")
            else:
                body = _(
                    "The space of the restore points was not counted; open this "
                    "window again to count it."
                )
            dialog = Adw.AlertDialog(heading=_("Nothing to free up now"), body=body)
            dialog.add_response("close", _("Close"))
            dialog.present(self)
            return
        dialog = Adw.Dialog(title=_("Free up space"), content_width=680)
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=18,
            margin_top=6,
            margin_bottom=24,
            margin_start=28,
            margin_end=28,
        )
        intro = Gtk.Box(spacing=18)
        intro.append(art("space.svg", 64))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER
        )
        texts.append(label(_("How many restore points should stay?"), "dialog-title"))
        reassurance = label("", "note-text")
        texts.append(reassurance)
        intro.append(texts)
        column.append(intro)

        rows = Gtk.ListBox(
            css_classes=["boxed-list", "cleanup"], selection_mode=Gtk.SelectionMode.NONE
        )
        # The choice keeping the most restore points that still frees at least
        # half of what the largest one does.
        freed = {k: self.with_older[order[k - 1]["name"]] for k in choices}
        chosen = next(k for k in choices if freed[k] >= freed[choices[-1]] / 2)
        selected = {"removed": chosen}
        group = None
        # The choice that frees most first, where the eye starts.
        for removed in reversed(choices):
            kept = len(order) - removed
            first = date(local(order[0]["created"]))
            last = date(local(order[removed - 1]["created"]))
            if kept == 1:
                title = _("Keep only the newest restore point")
            else:
                title = (
                    ngettext(
                        "Keep the %d newest restore point",
                        "Keep the %d newest restore points",
                        kept,
                    )
                    % kept
                )
            if removed == 1:
                # TRANSLATORS: %s is a date, e.g. "November 25".
                subtitle = _("Removes the restore point of %s") % first
            elif first == last:
                subtitle = ngettext(
                    # TRANSLATORS: "Removes 2 restore points of November 25"
                    "Removes %(count)d restore point of %(date)s",
                    "Removes %(count)d restore points of %(date)s",
                    removed,
                ) % {"count": removed, "date": first}
            else:
                subtitle = ngettext(
                    # TRANSLATORS: "Removes 8 restore points, from November 1 to November 6"
                    "Removes %(count)d restore point, from %(first)s to %(last)s",
                    "Removes %(count)d restore points, from %(first)s to %(last)s",
                    removed,
                ) % {"count": removed, "first": first, "last": last}
            check = Gtk.CheckButton(
                group=group, active=removed == chosen, valign=Gtk.Align.CENTER
            )
            group = group or check
            row = Adw.ActionRow(
                title=title, subtitle=subtitle, activatable_widget=check
            )
            row.add_prefix(check)
            amount = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER
            )
            amount.append(
                label(
                    GLib.format_size(freed[removed]),
                    "freed-number",
                    wrap=False,
                    xalign=1,
                )
            )
            # TRANSLATORS: under a size in the cleanup choices, "24 GB / freed".
            amount.append(label(_("freed"), "freed-word", wrap=False, xalign=1))
            row.add_suffix(amount)
            rows.append(row)

            def picked(button: Gtk.CheckButton, count: int = removed) -> None:
                if button.get_active():
                    selected["removed"] = count
                    show()

            check.connect("toggled", picked)
        column.append(rows)

        cancel = Gtk.Button(label=_("Cancel"), css_classes=["pill"])
        cancel.connect("clicked", lambda *_: dialog.close())
        remove = Gtk.Button(css_classes=["pill", "destructive-action"])
        buttons = Gtk.Box(
            spacing=12,
            homogeneous=True,
            margin_bottom=20,
            margin_start=28,
            margin_end=28,
        )
        buttons.append(cancel)
        buttons.append(remove)

        def show() -> None:
            removed = selected["removed"]
            if any(point["home"] for point in order[:removed]):
                reassurance.set_label(
                    _(
                        "Older copies of the system and of personal folders are "
                        "removed. The files you use now are not touched."
                    )
                )
            else:
                reassurance.set_label(
                    _(
                        "Only older copies of the system are removed. Your own files "
                        "are not touched."
                    )
                )
            remove.set_label(
                ngettext("Remove %d restore point", "Remove %d restore points", removed)
                % removed
            )

        def confirmed(*_args) -> None:
            dialog.close()
            names = [point["name"] for point in order[: selected["removed"]]]
            self.removal_dialog(names)

        remove.connect("clicked", confirmed)
        show()
        view = Adw.ToolbarView(content=column)
        view.add_top_bar(Adw.HeaderBar())
        view.add_bottom_bar(buttons)
        dialog.set_child(view)
        dialog.present(self)

    def browse(self, point: dict) -> None:
        def opened(ok: bool, out: str, err: str) -> None:
            if not ok:
                self.fail(err)
                return
            self.browsed = True
            Gtk.FileLauncher.new(Gio.File.new_for_path(out.strip())).launch(
                self, None, None
            )
            if not point["home"]:
                self.toasts.add_toast(
                    Adw.Toast(title=_("This restore point does not include /home."))
                )

        run(["browse", point["name"]], opened)

    def settings_page(self) -> None:
        if not self.settings:
            self.fail(self.settings_error)
            return
        enabled = dict(self.settings["enabled"])
        keep = dict(self.settings["keep"])
        home = self.settings["home"]
        pamac = self.pamac
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        intro = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["reach-card"]
        )
        reach = label("", "reach-title")
        intro.append(reach)
        intro.append(
            label(
                _(
                    "Each restore point is a moment the system can go back to. More "
                    "points reach further back and take more space; the oldest ones "
                    "are removed by themselves."
                ),
                "reach-text",
            )
        )
        column.append(intro)

        def show_reach() -> None:
            reach.set_label(reach_text(enabled, keep))

        cards = Gtk.FlowBox(
            homogeneous=True,
            max_children_per_line=2,
            selection_mode=Gtk.SelectionMode.NONE,
            column_spacing=12,
            row_spacing=12,
        )
        if pamac:

            def update_hint(count: int) -> str:
                keeps = (
                    ngettext(
                        "Keeps the last %d update", "Keeps the last %d updates", count
                    )
                    % count
                )
                # Pamac keeps them without an age limit when it says 0 days.
                if not pamac["days"]:
                    return keeps
                age = (
                    ngettext("for up to %d day", "for up to %d days", pamac["days"])
                    % pamac["days"]
                )
                # TRANSLATORS: e.g. "Keeps the last 5 updates, for up to 30 days".
                return _("%(keeps)s, %(age)s") % {"keeps": keeps, "age": age}

            cards.append(
                self.kind_card(
                    "update",
                    _("Before updating"),
                    _(
                        "The program manager saves the system right before it "
                        "installs or updates programs."
                    ),
                    "update.svg",
                    pamac["enabled"],
                    pamac["keep"],
                    50,
                    update_hint,
                    lambda _on, _count: None,
                )
            )
        for level, title, text, icon in (
            (
                "boot",
                _("At startup"),
                _("One each time the computer starts."),
                "boot.svg",
            ),
            (
                "hourly",
                _("Every hour"),
                _("For those who change the system all day. Takes more space."),
                "scheduled.svg",
            ),
            (
                "daily",
                _("Every day"),
                _("One a day. This is what we recommend."),
                "scheduled.svg",
            ),
            (
                "weekly",
                _("Every week"),
                _("Keeps the system as it was weeks ago."),
                "scheduled.svg",
            ),
            (
                "monthly",
                _("Every month"),
                _("Keeps the system as it was months ago."),
                "scheduled.svg",
            ),
        ):

            def toggled(on: bool, count: int, lv: str = level) -> None:
                enabled[lv] = on
                keep[lv] = count
                show_reach()

            cards.append(
                self.kind_card(
                    level,
                    title,
                    text,
                    icon,
                    enabled[level],
                    keep[level],
                    # A larger count kept in Timeshift's settings stays reachable.
                    max(99, keep[level]),
                    lambda count, lv=level: keep_text(lv, count),
                    toggled,
                )
            )

        column.append(label(_("Your files"), "section", margin_top=8))
        files = Gtk.Box(spacing=14, css_classes=["kind-card"])
        files.append(art("files.svg", 40))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        title = label(_("Include my files (/home)"), "kind-title")
        texts.append(title)
        texts.append(
            label(
                _(
                    "Restore points also keep documents, photos and downloads, and "
                    "take much more space. Going back then brings them back too; you "
                    "can turn that off when restoring."
                ),
                "kind-text",
            )
        )
        files.append(texts)
        switch = Gtk.Switch(active=home, valign=Gtk.Align.CENTER)
        switch.update_property([Gtk.AccessibleProperty.LABEL], [title.get_label()])
        switch.connect(
            "notify::active",
            lambda sw, _p: self.changes.__setitem__(
                "home", "yes" if sw.get_active() else "no"
            ),
        )
        files.append(switch)
        column.append(files)

        column.append(label(_("Automatic restore points"), "section", margin_top=8))
        column.append(cards)
        show_reach()
        page = self.push_page(_("Configure"), column, 920)
        page.connect("hidden", lambda *_: self.save_settings(None))

    def push_page(
        self, title: str, content: Gtk.Widget, width: int
    ) -> Adw.NavigationPage:
        """Opens a page over the restore points, with a labelled way back."""
        content.set_margin_top(18)
        content.set_margin_bottom(28)
        content.set_margin_start(24)
        content.set_margin_end(24)
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                child=Adw.Clamp(maximum_size=width, child=content),
            )
        )
        header = Adw.HeaderBar(show_back_button=False)
        header.pack_start(
            Gtk.Button(
                child=Adw.ButtonContent(
                    icon_name="go-previous-symbolic", label=_("Back")
                ),
                action_name="navigation.pop",
            )
        )
        view.add_top_bar(header)
        page = Adw.NavigationPage(title=title, child=view)
        self.nav.push(page)
        return page

    def kind_card(
        self,
        kind_id: str,
        title: str,
        text: str,
        icon: str,
        on: bool,
        count: int,
        most: int,
        hint: Callable[[int], str],
        changed: Callable[[bool, int], None],
    ) -> Gtk.Widget:
        """One kind of automatic restore point: on or off, and how many to keep."""
        card = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["kind-card"]
        )
        head = Gtk.Box(spacing=12)
        head.append(art(icon, 40))
        titles = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        heading = label(title, "kind-title", max_width_chars=24)
        titles.append(heading)
        titles.append(label(text, "kind-text", max_width_chars=24))
        head.append(titles)
        switch = Gtk.Switch(active=on, valign=Gtk.Align.START)
        switch.update_property([Gtk.AccessibleProperty.LABEL], [title])
        head.append(switch)
        card.append(head)

        # The row takes the height the tallest card in the row leaves, its
        # contents centered in it.
        foot = Gtk.Box(spacing=8, css_classes=["kind-foot"], sensitive=on, vexpand=True)
        meaning = label(hint(count), "kind-hint", hexpand=True, max_width_chars=20)
        meaning.set_valign(Gtk.Align.CENTER)
        foot.append(meaning)
        number = Gtk.Label(
            label=str(count), width_chars=2, css_classes=["numeric", "heading"]
        )
        fewer = Gtk.Button(
            icon_name="list-remove-symbolic",
            css_classes=["circular", "flat"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Keep fewer"),
        )
        more = Gtk.Button(
            icon_name="list-add-symbolic",
            css_classes=["circular", "flat"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Keep more"),
        )

        def save() -> None:
            current = int(number.get_label())
            self.changes[kind_id] = "yes" if switch.get_active() else "no"
            self.changes[f"{kind_id}-keep"] = str(current)
            changed(switch.get_active(), current)

        def step(delta: int) -> None:
            current = min(most, max(1, int(number.get_label()) + delta))
            number.set_label(str(current))
            meaning.set_label(hint(current))
            fewer.set_sensitive(current > 1)
            more.set_sensitive(current < most)
            save()

        def toggled(*_args) -> None:
            foot.set_sensitive(switch.get_active())
            save()

        fewer.set_sensitive(count > 1)
        more.set_sensitive(count < most)
        fewer.connect("clicked", lambda *_: step(-1))
        more.connect("clicked", lambda *_: step(1))
        switch.connect("notify::active", toggled)
        for widget in (fewer, number, more):
            foot.append(widget)
        card.append(foot)
        return card

    def save_settings(self, then: Callable[[], None] | None) -> None:
        if not self.changes:
            return
        words = [f"{key}={value}" for key, value in self.changes.items()]
        self.changes = {}

        def saved(ok: bool, out: str, err: str) -> None:
            if then is None:
                self.done_reload(ok, out, err)
            elif ok:
                then()
            else:
                self.fail(err)

        run(["set", *words], saved)

    def about_dialog(self) -> None:
        dialog = Adw.AboutDialog(
            application_name=_("Restore Points (Snapshots)"),
            application_icon="big-btrfs-snapshot",
            developer_name="BigLinux",
            website="https://www.biglinux.com.br",
            issue_url="https://github.com/biglinux/big-recovery/issues",
            license_type=Gtk.License.GPL_3_0,
            comments=_("Bring the system back to how it was at an earlier moment"),
        )
        # The package's version is the build date; running from a checkout
        # there is no package and the dialog shows none.
        result = subprocess.run(
            ["pacman", "-Q", "big-recovery"],
            capture_output=True,
            check=False,
            encoding="utf-8",
            timeout=5,
        )
        if result.returncode == 0:
            dialog.set_version(result.stdout.split()[-1])
        dialog.present(self)

    def restart(self) -> None:
        Gio.Subprocess.new(["systemctl", "reboot"], Gio.SubprocessFlags.NONE)
