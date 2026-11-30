"""The restore points window. Everything it shows and does goes through
big-btrfs-snapshot, run as root by pkexec except to read the schedule; this
file only draws and asks."""

import gettext
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

_ = gettext.gettext
ngettext = gettext.ngettext

CLI = "/usr/bin/big-btrfs-snapshot"
HERE = Path(__file__).parent
ART = HERE.parent / "art"
LEVELS = ("boot", "hourly", "daily", "weekly", "monthly")
# Timeshift's words for the replaced system a restore keeps.
BEFORE_RESTORING = "Before restoring '"


def run(
    args: list[str], done: Callable[[bool, str, str], None], as_root: bool = True
) -> None:
    """Runs big-btrfs-snapshot, as root unless told otherwise, and hands done
    its success and output."""
    process = Gio.Subprocess.new(
        ["pkexec", CLI, *args] if as_root else [CLI, *args],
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


def local(created: int) -> GLib.DateTime:
    return GLib.DateTime.new_from_unix_local(created)


def day_title(moment: GLib.DateTime) -> str:
    today = GLib.DateTime.new_now_local()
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
    today = GLib.DateTime.new_now_local()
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
        moment = GLib.DateTime.new_from_iso8601(
            restored.replace(" ", "T"), GLib.TimeZone.new_local()
        )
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
        self.pamac: dict | None = None
        # big-btrfs-snapshot settings: owner, enabled, keep, home and
        # restore_home; empty with settings_error saying why when they cannot
        # be read.
        self.settings: dict = {}
        self.settings_error = ""
        # Settings changed on the settings page, saved when it closes.
        self.changes: dict[str, str] = {}
        self.browsed = False
        self.toasts = Adw.ToastOverlay()
        self.view = Adw.ToolbarView(content=self.toasts)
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
        # A settings file that cannot be read must not keep a person from the
        # restore points themselves.
        def read(ok: bool, out: str, err: str) -> None:
            self.settings = json.loads(out) if ok else {}
            self.settings_error = "" if ok else err
            read_pamac(self.read_points)

        run(["settings"], read, as_root=False)

    def not_available(self, err: str) -> None:
        self.toasts.set_child(
            Adw.StatusPage(
                icon_name="dialog-warning-symbolic",
                title=_("Restore points are not available"),
                description=err,
            )
        )

    def read_points(self, pamac: dict | None) -> None:
        self.pamac = pamac

        def listed(ok: bool, out: str, err: str) -> None:
            if not ok:
                self.not_available(err)
                return
            self.points = json.loads(out)
            self.sizes = {}
            self.build()
            run(["sizes", "--json"], self.sized)

        run(["list", "--json"], listed)

    def sized(self, ok: bool, out: str, err: str) -> None:
        if not ok:
            return
        self.sizes = {entry["name"]: entry["frees"] for entry in json.loads(out)}
        # In place: rebuilding the list would drop a click on its way.
        for name, size in self.size_labels.items():
            frees = self.sizes.get(name)
            if frees is not None:
                size.set_label(GLib.format_size(frees))
                size.set_visible(True)
        if not self.points:
            return
        total = sum(frees for frees in self.sizes.values() if frees)
        # TRANSLATORS: "5 restore points · 11.3 GB", the space they take together.
        self.total_label.set_label(
            _("%(points)s · %(size)s")
            % {"points": self.count_text(), "size": GLib.format_size(total)}
        )

    def count_text(self) -> str:
        count = len(self.points)
        return ngettext("%d restore point", "%d restore points", count) % count

    def build(self) -> None:
        self.size_labels: dict[str, Gtk.Label] = {}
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
            heading = Gtk.Box(margin_top=10)
            heading.append(label(_("Saved restore points"), "section", hexpand=True))
            self.total_label = label(
                self.count_text(), "section-meta", wrap=False, valign=Gtk.Align.CENTER
            )
            heading.append(self.total_label)
            column.append(heading)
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
                icon_name="emblem-synchronizing-symbolic",
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        summary.append(label(self.schedule_text(), hexpand=True))
        texts.append(summary)
        buttons = Gtk.Box(spacing=10, margin_top=6, homogeneous=True)
        for icon, text, css, action in (
            (
                "list-add-symbolic",
                _("Create now"),
                ["pill", "suggested-action"],
                self.create_dialog,
            ),
            ("emblem-system-symbolic", _("Configure"), ["pill"], self.settings_page),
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
        """What makes restore points by itself, in one sentence."""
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
        ordered = sorted(self.points, key=lambda p: p["created"], reverse=True)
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
        self.size_labels[point["name"]] = size
        card.append(size)
        files = Gtk.Button(
            icon_name="folder-open-symbolic",
            css_classes=["flat", "circular"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("See files"),
        )
        files.update_property([Gtk.AccessibleProperty.LABEL], [_("See files")])
        files.connect("clicked", lambda *_: self.browse(point))
        card.append(files)
        restore = Gtk.Button(
            label=_("Restore"), css_classes=["restore"], valign=Gtk.Align.CENTER
        )
        restore.connect("clicked", lambda *_: self.restore_dialog(point, moment))
        card.append(restore)
        remove = Gtk.Button(
            label=_("Remove"),
            css_classes=["destructive-action", "remove"],
            valign=Gtk.Align.CENTER,
        )
        remove.set_sensitive(not point["in_use"])
        remove.connect("clicked", lambda *_: self.delete_dialog(point, moment))
        card.append(remove)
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
        go = Gtk.Button(label=_("Go back"), css_classes=["pill", "suggested-action"])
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
                elif notes:
                    left = Adw.AlertDialog(
                        heading=_("Restart to use the restored system."), body=notes
                    )
                    left.add_response("close", _("Close"))
                    left.present(self)
                self.reload()

            home_option = []
            if point["home"]:
                home_option = ["--home" if home.get_active() else "--no-home"]
            run(["restore", point["name"], *home_option], restored)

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
                    _("Frees %s") % GLib.format_size(frees),
                    "big-number",
                    wrap=False,
                    valign=Gtk.Align.CENTER,
                )
            )
            box.append(space)
        box.append(label(_("This cannot be undone."), "point-text", xalign=0.5))
        dialog.set_extra_child(box)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("delete", _("Remove"))
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "delete":
                run(["delete", point["name"]], self.done_reload)

        dialog.connect("response", answered)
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
