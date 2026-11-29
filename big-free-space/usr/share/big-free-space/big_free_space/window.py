"""The Free Up Space window: the disk at a glance, the recommended cleanup,
what to review before deleting, and what takes the disk. The system's part
of the cleanup goes through big-free-space, run as root by pkexec."""

import gettext
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("GioUnix", "2.0")
from gi.repository import Adw, Gio, GioUnix, GLib, GObject, Gtk, Pango

from big_free_space import space
from big_free_space.ring import UsageRing

_ = gettext.gettext
ngettext = gettext.ngettext

CLI = "/usr/bin/big-free-space"
HERE = Path(__file__).parent
ART = HERE.parent / "art"
ROOT = Path("/")
SNAPSHOTS_APP = "br.com.biglinux.BtrfsSnapshot.desktop"
# The cleanup's parts in the order they are listed; packages and journal are
# the words big-free-space takes.
PARTS = ("packages", "cache", "journal")
SYSTEM_PARTS = ("packages", "journal")
# The largest items a folder page lists; the others are summed in one line.
SHOWN_ITEMS = 100
# pkexec's own exit statuses: the person closed the password dialog, or the
# password was not an administrator's.
PKEXEC_DISMISSED = 126
PKEXEC_NOT_AUTHORIZED = 127


def display_name(path: Path) -> str:
    return os.fsencode(path.name).decode("utf-8", "replace")


def tile(icon: str, kind: str) -> Gtk.Box:
    """A colored square behind an icon, in the color of its part of the ring."""
    # Not expanding: the icon's hexpand would widen the tile across the row.
    box = Gtk.Box(
        css_classes=["kind-tile", kind], valign=Gtk.Align.CENTER, hexpand=False
    )
    box.append(
        Gtk.Image(
            icon_name=icon,
            hexpand=True,
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
        )
    )
    return box


def size_label(size: int | None = None) -> Gtk.Label:
    """A size in a column of sizes that line up."""
    return Gtk.Label(
        label="" if size is None else GLib.format_size(size),
        width_chars=9,
        xalign=1,
        css_classes=["heading", "numeric"],
    )


class FreeSpaceWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(
            application=app,
            title=_("Free Up Space"),
            default_width=1000,
            default_height=780,
            width_request=360,
            height_request=360,
        )
        provider = Gtk.CssProvider()
        provider.load_from_path(str(HERE / "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.part_texts = {
            "packages": (
                _("Program installation copies"),
                _("Old versions kept after updates. They can be downloaded again."),
            ),
            "cache": (
                _("Programs' temporary files"),
                _("Created by programs and created again when needed."),
            ),
            "journal": (
                _("Old system records"),
                _("Technical notes older than 7 days."),
            ),
        }
        self.chosen: dict[str, bool] = dict.fromkeys(PARTS, True)
        self.usage = shutil.disk_usage(ROOT)
        self.cleanup: space.Cleanup | None = None
        self.home: list[space.Entry] | None = None
        # Each measuring has its number; a result from an older one is dropped.
        self.generation = 0
        # The widgets of the open "What will be removed" page.
        self.page_sizes: dict[str, Gtk.Label] = {}
        self.page_button: Gtk.Button | None = None
        self.cleanup_view: Adw.NavigationPage | None = None
        self.nav = Adw.NavigationView()
        self.nav.connect("popped", self.on_popped)
        self.main = self.main_page()
        self.nav.add(self.main)
        self.set_content(self.nav)
        self.read_space()

    def main_page(self) -> Adw.NavigationPage:
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        column.append(self.hero())
        column.append(self.review_group())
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
        view = Adw.ToolbarView(content=self.scroller(column, 600))
        view.add_top_bar(header)
        return Adw.NavigationPage(title=_("Free Up Space"), child=view)

    def hero(self) -> Gtk.Box:
        """The card at the top: the ring, what the cleanup frees, its button."""
        self.ring = UsageRing(_("Disk usage"))
        self.title = Gtk.Label(
            css_classes=["title-2"], wrap=True, justify=Gtk.Justification.CENTER
        )
        self.sentence = Gtk.Label(
            css_classes=["dimmed"], wrap=True, justify=Gtk.Justification.CENTER
        )
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        texts.append(self.title)
        texts.append(self.sentence)
        self.main_button = self.free_button()
        measuring = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        measuring.append(Adw.Spinner())
        measuring.append(Gtk.Label(label=_("Measuring…"), css_classes=["dimmed"]))
        # The button and the spinner take the same place, so nothing moves
        # when the measuring ends.
        self.action = Gtk.Stack(vhomogeneous=True)
        self.action.add_named(self.main_button, "free")
        self.action.add_named(measuring, "measuring")
        links = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        for text, run in (
            (_("See what will be removed"), self.cleanup_page),
            (_("See what takes the disk"), lambda: self.folder_page(space.HOME)),
        ):
            link = Gtk.Button(label=text, css_classes=["flat"])
            link.connect("clicked", lambda _b, r=run: r())
            links.append(link)
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        actions.append(self.action)
        actions.append(links)
        hero = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=16,
            css_classes=["card", "hero"],
        )
        hero.append(self.ring)
        hero.append(texts)
        hero.append(actions)
        return hero

    def review_group(self) -> Adw.PreferencesGroup:
        review = Adw.PreferencesGroup(title=_("Review before deleting"))
        try:
            snapshots = GioUnix.DesktopAppInfo.new(SNAPSHOTS_APP)
        except TypeError:  # PyGObject's answer when it is not installed
            snapshots = None
        root_entry, _time = GioUnix.MountEntry.for_(str(ROOT))
        if snapshots and root_entry and root_entry.get_fs_type() == "btrfs":
            points = Adw.ActionRow(
                title=_("Old restore points"),
                subtitle=_("Choose which to remove in Restore Points"),
                activatable=True,
            )
            points.add_prefix(tile("document-open-recent-symbolic", "points"))
            points.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            points.connect("activated", lambda *_: self.open_snapshots(snapshots))
            review.add(points)
        self.trash_row = Adw.ActionRow(title=_("Trash"))
        self.trash_row.add_prefix(tile("user-trash-symbolic", "trash"))
        self.trash_size = size_label()
        self.trash_row.add_suffix(self.trash_size)
        self.trash_arrow = Gtk.Image(icon_name="go-next-symbolic")
        self.trash_row.add_suffix(self.trash_arrow)
        self.trash_row.connect("activated", lambda *_: self.confirm_trash())
        review.add(self.trash_row)
        return review

    def free_button(self) -> Gtk.Button:
        button = Gtk.Button(
            css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER
        )
        button.connect("clicked", lambda *_: self.confirm_cleanup())
        return button

    def read_space(self) -> None:
        """Reads the disk again: its total and free space at once, then the
        cleanup's sizes, then the rest of the home folder, each shown as it
        arrives."""
        self.generation += 1
        generation = self.generation
        self.usage = shutil.disk_usage(ROOT)
        self.cleanup = None
        self.home = None
        self.show_space()

        def work() -> None:
            cleanup = space.measure_cleanup(ROOT)
            GLib.idle_add(self.measured, generation, cleanup, None)
            home = space.folder_sizes(
                space.HOME, threading.Event(), {space.USER_CACHE: cleanup.cache}
            )
            GLib.idle_add(self.measured, generation, cleanup, home)

        threading.Thread(target=work, daemon=True).start()

    def measured(
        self,
        generation: int,
        cleanup: space.Cleanup,
        home: list[space.Entry] | None,
    ) -> None:
        if generation != self.generation:
            return
        self.cleanup = cleanup
        self.home = home
        self.show_space()

    def part_size(self, part: str) -> int:
        cleanup = self.cleanup
        if cleanup is None:
            return 0
        return {
            "packages": cleanup.packages,
            "cache": cleanup.cache,
            "journal": cleanup.journal,
        }[part]

    def chosen_parts(self) -> list[str]:
        """The parts switched on that have something to remove."""
        return [p for p in PARTS if self.chosen[p] and self.part_size(p)]

    def show_space(self) -> None:
        """Shows what is measured so far on the ring, the texts and buttons."""
        self.show_ring()
        self.show_cleanup()

    def show_ring(self) -> None:
        usage, cleanup = self.usage, self.cleanup
        values = {
            "free": GLib.format_size(usage.free),
            "total": GLib.format_size(usage.total),
        }
        parts = {}
        description = _("%(free)s free of %(total)s. Measuring the rest…") % values
        if cleanup is not None:
            parts["cache"] = cleanup.cache_here
            parts["trash"] = cleanup.trash_here
        if cleanup is not None and self.home is not None:
            parts["files"] = space.files_size(self.home, cleanup)
        # What is not measured yet is drawn with the system until it is.
        parts["system"] = max(0, usage.used - sum(parts.values()))
        if cleanup is not None and self.home is not None:
            values |= {part: GLib.format_size(size) for part, size in parts.items()}
            if cleanup.home_here:
                description = (
                    _(
                        "%(free)s free of %(total)s. Your files: %(files)s. "
                        "Temporary files: %(cache)s. Trash: %(trash)s. "
                        "System and programs: %(system)s."
                    )
                    % values
                )
            else:
                description = (
                    _(
                        "%(free)s free of %(total)s. System and programs: "
                        "%(system)s. Your files are on another disk."
                    )
                    % values
                )
        self.ring.set_usage(
            usage.total,
            usage.free,
            parts,
            (values["free"], _("free of %s") % values["total"]),
            description,
        )

    def show_cleanup(self) -> None:
        usage, cleanup = self.usage, self.cleanup
        total = sum(self.part_size(p) for p in self.chosen_parts())
        if space.low_space(usage.total, usage.free):
            self.sentence.set_label(
                _("The disk is almost full. Photos, documents and conversations stay.")
            )
        else:
            self.sentence.set_label(
                _(
                    "Installation copies, temporary files and old records. "
                    "Photos, documents and conversations stay."
                )
            )
        if cleanup is None:
            self.title.set_label(_("Measuring what can go…"))
            self.action.set_visible_child_name("measuring")
            self.trash_size.set_label("")
            self.trash_row.set_subtitle(_("Also the trash of other drives"))
            self.trash_row.set_activatable(False)
            self.trash_arrow.set_opacity(0)
        else:
            if total:
                self.title.set_label(
                    _("You can free up to %s") % GLib.format_size(total)
                )
            else:
                self.title.set_label(_("Nothing to remove now"))
            self.action.set_visible_child_name("free")
            self.trash_size.set_label(
                GLib.format_size(cleanup.trash) if cleanup.trash else ""
            )
            self.trash_row.set_subtitle(
                _("Also the trash of other drives")
                if cleanup.trash
                else _("The trash is empty")
            )
            self.trash_row.set_activatable(bool(cleanup.trash))
            self.trash_arrow.set_opacity(1 if cleanup.trash else 0)
        for button in (self.main_button, self.page_button):
            if button is None:
                continue
            button.set_sensitive(bool(total))
            button.set_label(
                _("Free up to %s") % GLib.format_size(total)
                if total
                else _("Free space")
            )
        for part, size in self.page_sizes.items():
            size.set_label(
                GLib.format_size(self.part_size(part)) if cleanup else _("Measuring…")
            )

    def cleanup_page(self) -> None:
        group = Adw.PreferencesGroup()
        self.page_sizes = {}
        for part in PARTS:
            title, text = self.part_texts[part]
            row = Adw.ActionRow(title=title, subtitle=text)
            self.page_sizes[part] = size_label()
            row.add_suffix(self.page_sizes[part])
            switch = Gtk.Switch(active=self.chosen[part], valign=Gtk.Align.CENTER)
            switch.update_property([Gtk.AccessibleProperty.LABEL], [title])
            switch.connect("notify::active", self.on_choose, part)
            row.add_suffix(switch)
            row.set_activatable_widget(switch)
            group.add(row)
        self.page_button = self.free_button()
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        column.append(group)
        column.append(
            Gtk.Label(
                label=_("Photos, documents and conversations are not in this cleanup."),
                css_classes=["dimmed"],
                wrap=True,
                xalign=0,
            )
        )
        column.append(self.page_button)
        self.show_space()
        self.cleanup_view = self.push_page(_("What will be removed"), column)

    def on_choose(
        self, switch: Gtk.Switch, _pspec: GObject.ParamSpec, part: str
    ) -> None:
        self.chosen[part] = switch.get_active()
        self.show_space()

    def on_popped(self, _nav: Adw.NavigationView, page: Adw.NavigationPage) -> None:
        if page is self.cleanup_view:
            self.page_sizes = {}
            self.page_button = None

    def confirm_cleanup(self) -> None:
        parts = self.chosen_parts()
        total = sum(self.part_size(p) for p in parts)
        dialog = Adw.AlertDialog(
            heading=_("Free up to %s?") % GLib.format_size(total),
            prefer_wide_layout=True,
        )
        listed = Gtk.Grid(column_spacing=24, row_spacing=6, halign=Gtk.Align.CENTER)
        for index, part in enumerate(parts):
            listed.attach(
                Gtk.Label(
                    label=self.part_texts[part][0], xalign=0, wrap=True, hexpand=True
                ),
                0,
                index,
                1,
                1,
            )
            listed.attach(size_label(self.part_size(part)), 1, index, 1, 1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.append(listed)
        box.append(
            Gtk.Label(
                label=_(
                    "Photos, documents, conversations and installed programs stay. "
                    "This cannot be undone; programs create again what they need."
                ),
                wrap=True,
                justify=Gtk.Justification.CENTER,
            )
        )
        dialog.set_extra_child(box)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("free", _("Free up to %s") % GLib.format_size(total))
        dialog.set_response_appearance("free", Adw.ResponseAppearance.SUGGESTED)

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            if response != "free":
                return
            self.clean(
                [p for p in parts if p in SYSTEM_PARTS],
                (lambda: space.empty_dir(space.USER_CACHE))
                if "cache" in parts
                else None,
                [space.PACKAGE_CACHE, space.JOURNAL, space.USER_CACHE],
            )

        dialog.connect("response", answered)
        dialog.present(self)

    def open_snapshots(self, app: GioUnix.DesktopAppInfo) -> None:
        try:
            app.launch([], self.get_display().get_app_launch_context())
        except GLib.Error as error:
            self.fail(error.message)

    def confirm_trash(self) -> None:
        cleanup = self.cleanup
        if cleanup is None:
            return
        folders = cleanup.trash_folders
        dialog = Adw.AlertDialog(
            heading=_("Empty the trash?"),
            body=_(
                "Deletes %s of files in the trash, also on other drives. "
                "This cannot be undone."
            )
            % GLib.format_size(cleanup.trash),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("open", _("Open Trash"))
        dialog.add_response("empty", _("Empty Trash"))
        dialog.set_response_appearance("empty", Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "open":
                Gtk.UriLauncher.new("trash:///").launch(self, None, self.launched)
            elif response == "empty":
                self.clean([], lambda: space.empty_trash(folders), folders)

        dialog.connect("response", answered)
        dialog.present(self)

    def clean(
        self, system: list[str], user: Callable[[], None] | None, paths: list[Path]
    ) -> None:
        """Removes the system's parts with one password, then the person's own,
        and shows what the disks holding paths gained."""
        before = space.free_space(paths)
        status = Adw.StatusPage(
            title=_("Freeing space…"),
            child=Adw.Spinner(width_request=32, height_request=32),
        )
        progress = self.push_page(_("Free Up Space"), status)
        progress.set_can_pop(False)

        def user_part() -> None:
            try:
                if user is not None:
                    user()
            except OSError as error:
                GLib.idle_add(self.clean_failed, str(error))
                return
            # btrfs returns freed space when its transaction commits.
            os.sync()
            freed = max(0, space.free_space(paths) - before)
            usage = shutil.disk_usage(ROOT)
            GLib.idle_add(self.show_result, freed, usage.free, usage.total)

        def root_done(status: int, err: str) -> None:
            if status == PKEXEC_DISMISSED:
                progress.set_can_pop(True)
                self.nav.pop()
                return
            if status == PKEXEC_NOT_AUTHORIZED:
                self.clean_failed(
                    _("This needs the password of an administrator of this computer.")
                )
                return
            if status != 0:
                self.clean_failed(err)
                return
            threading.Thread(target=user_part, daemon=True).start()

        if system:
            self.run_root(system, root_done)
        else:
            threading.Thread(target=user_part, daemon=True).start()

    def run_root(self, parts: list[str], done: Callable[[int, str], None]) -> None:
        """Runs big-free-space as root and hands done its exit status, -1 when
        it did not run to its end, and its error output."""
        try:
            process = Gio.Subprocess.new(
                ["pkexec", CLI, *parts],
                Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE,
            )
        except GLib.Error as error:
            done(-1, error.message)
            return

        def finished(proc: Gio.Subprocess, result: Gio.AsyncResult) -> None:
            _ok, _out, err = proc.communicate_utf8_finish(result)
            status = proc.get_exit_status() if proc.get_if_exited() else -1
            done(status, (err or "").strip())

        process.communicate_utf8_async(None, None, finished)

    def clean_failed(self, message: str) -> None:
        self.nav.replace([self.main])
        self.read_space()
        self.fail(message)

    def show_result(self, freed: int, free: int, total: int) -> None:
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            halign=Gtk.Align.CENTER,
            margin_top=24,
        )
        box.append(
            Gtk.Image(
                file=str(ART / "freed.svg"),
                pixel_size=96,
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        box.append(
            Gtk.Label(
                label=_("Freed %s") % GLib.format_size(freed),
                css_classes=["title-1"],
                wrap=True,
                justify=Gtk.Justification.CENTER,
            )
        )
        box.append(
            Gtk.Label(
                label=_("Now there is %(free)s free of %(total)s.")
                % {
                    "free": GLib.format_size(free),
                    "total": GLib.format_size(total),
                },
                wrap=True,
                justify=Gtk.Justification.CENTER,
            )
        )
        self.read_space()
        result = self.page(_("Free Up Space"), box, 600)
        self.nav.replace([self.main, result])

    def folder_page(self, folder: Path) -> None:
        """A folder's items by size, read on a worker that stops when the page
        closes. It shows where the space is and never offers to delete."""
        cancelled = threading.Event()
        at_home = folder == space.HOME
        name = _("Home folder") if at_home else display_name(folder)
        head, total = self.folder_head(
            folder, name, "go-home-symbolic" if at_home else "folder-symbolic"
        )
        items = Gtk.ListBox(
            css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE
        )
        measuring = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=24)
        measuring.append(Adw.Spinner())
        measuring.append(Gtk.Label(label=_("Measuring…"), css_classes=["dimmed"]))
        stack = Gtk.Stack()
        stack.add_named(measuring, "measuring")
        stack.add_named(items, "items")
        stack.add_named(
            Gtk.Label(
                label=_("This folder is empty."), css_classes=["dimmed"], margin_top=24
            ),
            "empty",
        )
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        column.append(head)
        column.append(stack)
        column.append(
            Gtk.Label(
                label=_(
                    "Shows where the space is; you decide what to do by opening "
                    "the folder."
                ),
                css_classes=["dimmed"],
                wrap=True,
                xalign=0,
            )
        )

        def show(entries: list[space.Entry]) -> None:
            if cancelled.is_set():
                return
            whole = sum(e.size for e in entries)
            total.set_label(_("%s in total") % GLib.format_size(whole))
            for entry in entries[:SHOWN_ITEMS]:
                items.append(self.entry_row(entry, whole))
            rest = entries[SHOWN_ITEMS:]
            if rest:
                count = len(rest)
                items.append(
                    Adw.ActionRow(
                        use_markup=False,
                        title=ngettext(
                            "%(count)d more item, %(size)s together",
                            "%(count)d more items, %(size)s together",
                            count,
                        )
                        % {
                            "count": count,
                            "size": GLib.format_size(sum(e.size for e in rest)),
                        },
                    )
                )
            stack.set_visible_child_name("items" if entries else "empty")

        if at_home and self.home is not None:
            show(self.home)
        else:
            threading.Thread(
                target=lambda: GLib.idle_add(
                    show, space.folder_sizes(folder, cancelled)
                ),
                daemon=True,
            ).start()
        title = _("What takes the disk") if at_home else name
        page = self.push_page(title, column)
        page.connect("hidden", lambda *_: cancelled.set())

    def folder_head(
        self, folder: Path, name: str, icon: str
    ) -> tuple[Gtk.Box, Gtk.Label]:
        """The folder's name, a label for its total, and the way to open it."""
        head = Gtk.Box(spacing=8)
        head.append(
            Gtk.Image(icon_name=icon, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        )
        head.append(
            Gtk.Label(
                label=name,
                css_classes=["heading"],
                ellipsize=Pango.EllipsizeMode.MIDDLE,
                xalign=0,
            )
        )
        total = Gtk.Label(css_classes=["dimmed", "numeric"], hexpand=True, xalign=0)
        head.append(total)
        open_button = Gtk.Button(
            child=Adw.ButtonContent(
                icon_name="folder-open-symbolic", label=_("Open in file manager")
            )
        )
        open_button.connect(
            "clicked",
            lambda *_: Gtk.FileLauncher.new(Gio.File.new_for_path(str(folder))).launch(
                self, None, self.launched
            ),
        )
        head.append(open_button)
        return head, total

    def entry_row(self, entry: space.Entry, whole: int) -> Adw.ActionRow:
        row = Adw.ActionRow(
            title=display_name(entry.path), use_markup=False, activatable=entry.folder
        )
        row.add_prefix(
            tile(
                "folder-symbolic" if entry.folder else "text-x-generic-symbolic",
                "files",
            )
        )
        share = Gtk.LevelBar(
            value=entry.size / whole if whole else 0,
            width_request=160,
            valign=Gtk.Align.CENTER,
        )
        # Without the offsets a small share keeps the accent color, not a warning's.
        for offset in (
            Gtk.LEVEL_BAR_OFFSET_LOW,
            Gtk.LEVEL_BAR_OFFSET_HIGH,
            Gtk.LEVEL_BAR_OFFSET_FULL,
        ):
            share.remove_offset_value(offset)
        share.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Share of the folder")]
        )
        row.add_suffix(share)
        row.add_suffix(size_label(entry.size))
        # Files have no way in, but keep the sizes of the folders in line.
        row.add_suffix(
            Gtk.Image(icon_name="go-next-symbolic", opacity=1 if entry.folder else 0)
        )
        if entry.folder:
            row.connect("activated", lambda *_: self.folder_page(entry.path))
        return row

    def scroller(self, content: Gtk.Widget, width: int) -> Gtk.ScrolledWindow:
        # The margins go around the clamp, so the content gets the whole width.
        clamp = Adw.Clamp(
            maximum_size=width,
            child=content,
            margin_top=24,
            margin_bottom=32,
            margin_start=24,
            margin_end=24,
        )
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=clamp)

    def page(self, title: str, content: Gtk.Widget, width: int) -> Adw.NavigationPage:
        """A page over the main one, with a labelled way back."""
        view = Adw.ToolbarView(content=self.scroller(content, width))
        header = Adw.HeaderBar(show_back_button=False)
        back = Gtk.Button(
            child=Adw.ButtonContent(icon_name="go-previous-symbolic", label=_("Back")),
            action_name="navigation.pop",
        )
        header.pack_start(back)
        view.add_top_bar(header)
        page = Adw.NavigationPage(title=title, child=view)
        page.bind_property("can-pop", back, "visible", GObject.BindingFlags.SYNC_CREATE)
        return page

    def push_page(
        self, title: str, content: Gtk.Widget, width: int = 600
    ) -> Adw.NavigationPage:
        page = self.page(title, content, width)
        self.nav.push(page)
        return page

    def launched(self, launcher: Gtk.UriLauncher | Gtk.FileLauncher, result) -> None:
        try:
            launcher.launch_finish(result)
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.fail(error.message)

    def fail(self, message: str) -> None:
        dialog = Adw.AlertDialog(heading=_("It did not work"), body=message)
        dialog.add_response("close", _("Close"))
        dialog.present(self)

    def about_dialog(self) -> None:
        dialog = Adw.AboutDialog(
            application_name=_("Free Up Space"),
            application_icon="big-free-space",
            developer_name="BigLinux",
            website="https://www.biglinux.com.br",
            issue_url="https://github.com/biglinux/big-recovery/issues",
            license_type=Gtk.License.GPL_3_0,
            comments=_("See what takes the disk and remove what programs create again"),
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
