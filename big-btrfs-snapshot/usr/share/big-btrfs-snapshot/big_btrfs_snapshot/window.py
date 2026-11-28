"""The restore points window. Everything it shows and does goes through
big-btrfs-snapshot, run as root by pkexec; this file only draws and asks."""

import gettext
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

_ = gettext.gettext
ngettext = gettext.ngettext

CLI = "/usr/bin/big-btrfs-snapshot"
CONFIG = Path("/etc/big-btrfs-snapshot.conf")
HERE = Path(__file__).parent
ART = HERE.parent / "art"
LEVELS = ("boot", "hourly", "daily", "weekly", "monthly")
DEFAULT_KEEP = {"boot": 5, "hourly": 6, "daily": 5, "weekly": 3, "monthly": 2}
# Timeshift's words for the replaced system a restore keeps.
BEFORE_RESTORING = "Before restoring '"


def run(args: list[str], done: Callable[[bool, str, str], None]) -> None:
    """Runs big-btrfs-snapshot as root and hands done its success and output."""
    process = Gio.Subprocess.new(
        ["pkexec", CLI, *args],
        Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
    )

    def finished(proc: Gio.Subprocess, result: Gio.AsyncResult) -> None:
        _ok, out, err = proc.communicate_utf8_finish(result)
        message = err.strip().removeprefix("big-btrfs-snapshot: ")
        done(proc.get_successful(), out, message)

    process.communicate_utf8_async(None, None, finished)


def art(name: str, size: int) -> Gtk.Image:
    image = Gtk.Image.new_from_file(str(ART / name))
    image.set_pixel_size(size)
    image.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
    return image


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


def read_settings() -> tuple[dict[str, bool], dict[str, int], bool]:
    """The schedule as the settings file says; Timeshift's defaults before the
    first run writes it."""
    enabled = {level: level == "daily" for level in LEVELS}
    keep = dict(DEFAULT_KEEP)
    home = False
    try:
        lines = CONFIG.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return enabled, keep, home
    for line in lines:
        key, _sep, value = line.partition("=")
        name = key.removesuffix("_KEEP").lower()
        if key == "HOME":
            home = value == "yes"
        elif name in LEVELS and key.endswith("_KEEP") and value.isdigit():
            keep[name] = int(value)
        elif name in LEVELS:
            enabled[name] = value == "yes"
    return enabled, keep, home


class SnapshotsWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(
            application=app,
            title=_("Restore Points"),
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
        self.set_content(self.view)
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
        # A restore point open in a file manager stays mounted until closed;
        # the window waits, since closing it would also stop the unbrowse.
        if not self.browsed:
            return False
        self.browsed = False

        def closed(ok: bool, _out: str, err: str) -> None:
            if not ok:
                # Still open, in use: the next close tries again.
                self.browsed = True
                self.fail(err)
                return
            self.close()

        run(["unbrowse"], closed)
        return True

    def show_loading(self) -> None:
        self.toasts.set_child(
            Adw.StatusPage(child=Adw.Spinner(width_request=32, height_request=32))
        )

    def reload(self) -> None:
        def listed(ok: bool, out: str, err: str) -> None:
            if not ok:
                self.toasts.set_child(
                    Adw.StatusPage(
                        icon_name="dialog-warning-symbolic",
                        title=_("Restore points are not available"),
                        description=err,
                    )
                )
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
        column.append(self.strip())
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
            column.append(label(_("Saved restore points"), "section", margin_top=6))
            column.append(self.timeline())
        self.toasts.set_child(
            Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                child=Adw.Clamp(maximum_size=920, child=column),
            )
        )

    def hero(self) -> Gtk.Widget:
        box = Gtk.Box(spacing=20, css_classes=["hero"])
        box.append(art("hero.svg", 104))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            valign=Gtk.Align.CENTER,
            hexpand=True,
        )
        texts.append(
            label(_("Bring the system back to a moment when it worked"), "hero-title")
        )
        buttons = Gtk.Box(spacing=10)
        create = Gtk.Button(
            child=Adw.ButtonContent(
                icon_name="list-add-symbolic", label=_("Create now")
            ),
            css_classes=["pill", "suggested-action"],
        )
        create.connect("clicked", lambda *_: self.create_dialog())
        buttons.append(create)
        explain = Gtk.Button(
            child=Adw.ButtonContent(
                icon_name="help-about-symbolic", label=_("How it works")
            ),
            css_classes=["pill"],
        )
        explain.connect("clicked", lambda *_: self.explain_dialog())
        buttons.append(explain)
        texts.append(buttons)
        box.append(texts)
        return box

    def explain_dialog(self) -> None:
        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=18,
            margin_start=28,
            margin_end=28,
            margin_bottom=24,
        )
        for icon, title, text in (
            (
                "hero.svg",
                _("A photo of the system"),
                _(
                    "A restore point saves the system as it was at one moment: "
                    "the programs, the updates and the settings."
                ),
            ),
            (
                "space.svg",
                _("Takes little space"),
                _(
                    "It is ready in a second, because btrfs keeps only what "
                    "changes afterwards. For example, if an update replaces 500 MB "
                    "of programs, the restore point keeps those old 500 MB, not a "
                    "copy of the whole system. So the older it is, the more space "
                    "it takes."
                ),
            ),
            (
                "update.svg",
                _("Made automatically"),
                _(
                    "One is made before every update and on the schedule you "
                    "choose. You can also make one with “Create now”, for example "
                    "before testing a new program."
                ),
            ),
            (
                "before.svg",
                _("When something goes wrong"),
                _(
                    "If the computer stops working well, for example after an "
                    "update, choose a moment when it worked, click “Restore” and "
                    "restart. The system as it is now is kept as a new restore "
                    "point, so you can undo it."
                ),
            ),
            (
                "boot.svg",
                _("If the system does not start"),
                _(
                    "The restore points also appear in the menu shown when the "
                    "computer turns on."
                ),
            ),
            (
                "files.svg",
                _("Your files"),
                _(
                    "Your documents, photos and downloads (/home) stay as they "
                    "are, unless the restore point includes them and you choose "
                    "to bring them back too."
                ),
            ),
        ):
            row = Gtk.Box(spacing=16)
            image = art(icon, 40)
            image.set_valign(Gtk.Align.START)
            row.append(image)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            texts.append(label(title, "heading"))
            texts.append(label(text, hexpand=True))
            row.append(texts)
            body.append(row)
        body.append(
            label(
                _(
                    "Restore points are on the same disk as the system: if the "
                    "disk breaks, they are lost with it. Keep copies of important "
                    "files on another disk too."
                ),
                "point-text",
            )
        )
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(
                child=body,
                propagate_natural_height=True,
                hscrollbar_policy=Gtk.PolicyType.NEVER,
            )
        )
        view.add_top_bar(Adw.HeaderBar())
        dialog = Adw.Dialog(
            title=_("How restore points work"), content_width=560, child=view
        )
        dialog.present(self)

    def strip(self) -> Gtk.Widget:
        enabled, _keep, _home = read_settings()
        names = {
            "boot": _("At startup"),
            "hourly": _("Hourly"),
            "daily": _("Daily"),
            "weekly": _("Weekly"),
            "monthly": _("Monthly"),
        }
        on = [names[level] for level in LEVELS if enabled[level]]
        schedule = ", ".join(on) if on else _("Automatic points off")
        change = Gtk.Button(label=_("Configure"), valign=Gtk.Align.CENTER)
        change.connect("clicked", lambda *_: self.settings_dialog())
        box = Gtk.Box(css_classes=["strip"], homogeneous=True)
        for icon, text, action in (
            ("scheduled.svg", schedule, change),
            ("update.svg", _("Before every update"), None),
            ("space.svg", _("Keeps only what changed"), None),
        ):
            item = Gtk.Box(spacing=10, css_classes=["strip-item"])
            item.append(art(icon, 32))
            item.append(
                label(text, "strip-text", valign=Gtk.Align.CENTER, hexpand=True)
            )
            if action:
                item.append(action)
            box.append(item)
        return box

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
            label=_("Remove"), css_classes=["flat"], valign=Gtk.Align.CENTER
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
        home = Gtk.Switch(valign=Gtk.Align.CENTER)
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
            choice.append(label(_("What changed since then is lost"), "home-warn"))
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

            def restored(ok: bool, _out: str, err: str) -> None:
                dialog.close()
                if not ok:
                    self.fail(err)
                self.reload()

            run(
                ["restore", point["name"], *(["--home"] if home.get_active() else [])],
                restored,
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

    def settings_dialog(self) -> None:
        enabled, keep, home = read_settings()
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title=_("Automatic points"),
            description=_("Each kind keeps only the most recent."),
        )
        changes: dict[str, str] = {}
        for level, title, icon in (
            ("boot", _("At startup"), "boot.svg"),
            ("hourly", _("Hourly"), "scheduled.svg"),
            ("daily", _("Daily"), "scheduled.svg"),
            ("weekly", _("Weekly"), "scheduled.svg"),
            ("monthly", _("Monthly"), "scheduled.svg"),
        ):
            row = Adw.ExpanderRow(
                title=title,
                subtitle=_("Recommended") if level == "daily" else "",
                show_enable_switch=True,
                enable_expansion=enabled[level],
                expanded=enabled[level],
            )
            row.add_prefix(art(icon, 32))
            spin = Adw.SpinRow.new_with_range(1, 99, 1)
            spin.set_title(_("Keep"))
            spin.set_value(keep[level])
            row.connect(
                "notify::enable-expansion",
                lambda r, _p, lv=level: changes.__setitem__(
                    lv, "yes" if r.get_enable_expansion() else "no"
                ),
            )
            spin.connect(
                "notify::value",
                lambda s, _p, lv=level: changes.__setitem__(
                    f"{lv}-keep", str(int(s.get_value()))
                ),
            )
            row.add_row(spin)
            group.add(row)
        page.add(group)
        home_group = Adw.PreferencesGroup()
        home_row = Adw.SwitchRow(title=_("Include my files (/home)"), active=home)
        home_row.connect(
            "notify::active",
            lambda r, _p: changes.__setitem__(
                "home", "yes" if r.get_active() else "no"
            ),
        )
        home_group.add(home_row)
        page.add(home_group)
        dialog = Adw.PreferencesDialog(title=_("Automatic points"))
        dialog.add(page)

        def closed(*_args) -> None:
            if changes:
                run(
                    ["set", *(f"{key}={value}" for key, value in changes.items())],
                    self.done_reload,
                )

        dialog.connect("closed", closed)
        dialog.present(self)

    def about_dialog(self) -> None:
        dialog = Adw.AboutDialog(
            application_name=_("Restore Points"),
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
