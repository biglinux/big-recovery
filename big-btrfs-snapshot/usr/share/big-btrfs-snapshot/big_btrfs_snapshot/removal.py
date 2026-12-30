"""Removing restore points: the question about one, the choice of how many to
keep, and the dialog that follows the removal."""

import gettext
from collections.abc import Callable

from gi.repository import Adw, Gio, GLib, Gtk

from big_btrfs_snapshot.points import (
    LITTLE,
    SpaceCount,
    date,
    date_time,
    local,
    newest_whole,
)
from big_btrfs_snapshot.tool import run_steps
from big_btrfs_snapshot.widgets import Note, art, label
from big_recovery_kit import commands, interface

_ = gettext.gettext
ngettext = gettext.ngettext


def free_space() -> int:
    """The free space of the running system's disk."""
    info = Gio.File.new_for_path("/").query_filesystem_info("filesystem::free", None)
    return info.get_attribute_uint64("filesystem::free")


def confirm_removal(
    parent: Gtk.Widget,
    moment: GLib.DateTime,
    frees: int | None,
    remove: Callable[[], None],
) -> None:
    """Asks before removing one restore point; frees is None when not known."""
    dialog = Adw.AlertDialog(
        # TRANSLATORS: %s is a date and time, e.g. "November 25, 22:05".
        heading=_("Remove the restore point of %s?") % date_time(moment)
    )
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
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
    dialog.connect("response::delete", lambda *_: remove())
    dialog.present(parent)


class Step(Gtk.Box):
    """One step of a removal: its mark, its name, and a line under it."""

    def __init__(self, text: str) -> None:
        super().__init__(spacing=12)
        self.mark = Gtk.Stack(valign=Gtk.Align.START, margin_top=2)
        for name, widget in (
            ("waiting", Gtk.Box(width_request=20, height_request=20)),
            ("busy", Adw.Spinner(width_request=20, height_request=20)),
            (
                "done",
                Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"]),
            ),
            (
                "failed",
                Gtk.Image(icon_name="dialog-error-symbolic", css_classes=["error"]),
            ),
        ):
            self.mark.add_named(widget, name)
        self.title = label(text, "step-title", "dim-label")
        self.line = label("", "step-text", visible=False)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.append(self.title)
        texts.append(self.line)
        self.append(self.mark)
        self.append(texts)

    def begin(self) -> None:
        self.mark.set_visible_child_name("busy")
        self.title.remove_css_class("dim-label")

    def end(self, worked: bool) -> None:
        self.mark.set_visible_child_name("done" if worked else "failed")

    def say(self, text: str) -> None:
        self.line.set_label(text)
        self.line.set_visible(True)


class RemovalDialog(Adw.Dialog):
    """Removes restore points, showing each step: the removal, the boot menu,
    and the space btrfs frees after it. `reload` reads the restore points again."""

    def __init__(self, names: list[str], reload: Callable[[], None]) -> None:
        super().__init__(
            title=_("Removing restore points"), content_width=520, can_close=False
        )
        self.names = names
        self.reload = reload
        self.reloaded = False
        self.removed = 0
        self.free_before = free_space()
        self.steps = {
            "remove": Step(
                ngettext(
                    "Removing %d restore point",
                    "Removing %d restore points",
                    len(names),
                )
                % len(names)
            ),
            "boot-menu": Step(_("Updating the boot menu")),
            "freeing": Step(_("Freeing the space on the disk")),
        }
        # The step under way, a key of `steps`; empty before and after.
        self.current = ""
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_top=6,
            margin_bottom=24,
            margin_start=28,
            margin_end=28,
        )
        for step in self.steps.values():
            column.append(step)
        self.hint = label(
            _("You can close this: the disk goes on freeing the space."),
            "step-text",
            visible=False,
            margin_top=6,
        )
        self.outcome = label("", "freed-number", visible=False, margin_top=6)
        self.problem = label("", "note-text", "error", visible=False)
        column.append(self.hint)
        column.append(self.outcome)
        column.append(self.problem)
        self.close_button = Gtk.Button(
            label=_("Close"),
            css_classes=["pill", "suggested-action"],
            sensitive=False,
            margin_bottom=20,
            margin_start=28,
            margin_end=28,
        )
        self.close_button.connect("clicked", interface.weakly(self.close_clicked))
        view = Adw.ToolbarView(content=column)
        view.add_top_bar(Adw.HeaderBar(show_end_title_buttons=False))
        view.add_bottom_bar(self.close_button)
        self.set_child(view)
        self.connect("closed", self.on_closed)

    def start(self, parent: Gtk.Widget) -> None:
        self.begin("remove")
        self.present(parent)
        run_steps(["delete", *self.names], self.read, self.finish)

    def close_clicked(self, _button: Gtk.Button) -> None:
        self.close()

    def on_closed(self, _dialog: Adw.Dialog) -> None:
        self.current = ""

    def begin(self, key: str) -> None:
        self.end()
        self.current = key
        self.steps[key].begin()

    def end(self) -> None:
        if self.current:
            # A restore point that stays (in use) is said once the run ends.
            stayed = self.current == "remove" and self.removed < len(self.names)
            self.steps[self.current].end(worked=not stayed)
        self.current = ""

    def read(self, line: dict) -> None:
        """One object the tool printed."""
        if "removed" in line:
            self.removed += 1
            if len(self.names) > 1:
                self.steps["remove"].say(
                    # TRANSLATORS: "3 of 8" restore points removed.
                    _("%(done)d of %(all)d")
                    % {"done": self.removed, "all": len(self.names)}
                )
        elif line.get("step") in self.steps:
            self.begin(line["step"])
            if self.current == "freeing":
                # The restore points are gone and the menu is right; on a
                # large disk btrfs may take minutes more to free the space.
                GLib.timeout_add_seconds(1, self.show_freed)
                self.hint.set_visible(True)
                self.allow_close()
                self.reloaded = True
                self.reload()

    def freed(self) -> int:
        return max(0, free_space() - self.free_before)

    def show_freed(self) -> bool:
        if self.current != "freeing":
            return GLib.SOURCE_REMOVE
        # The space shows as free at each btrfs commit, so it grows in steps.
        if freed := self.freed():
            self.steps["freeing"].say(
                # TRANSLATORS: "12.3 GB freed so far", while btrfs frees it.
                _("%s freed so far") % GLib.format_size(freed)
            )
        return GLib.SOURCE_CONTINUE

    def allow_close(self) -> None:
        self.set_can_close(True)
        self.close_button.set_sensitive(True)

    def finish(self, result: commands.Result) -> None:
        self.allow_close()
        if result.cancelled:
            self.close()
            return
        self.end()
        self.hint.set_visible(False)
        self.steps["freeing"].line.set_visible(False)
        # A step that did not work warns without failing the removal.
        self.problem.set_label(result.message)
        self.problem.set_visible(bool(result.message))
        if result.ok:
            self.set_title(_("Restore points removed"))
            if freed := self.freed():
                # TRANSLATORS: "98.4 GB freed", once the removal ended.
                self.outcome.set_label(_("%s freed") % GLib.format_size(freed))
                self.outcome.set_visible(True)
        else:
            self.set_title(_("It did not work"))
        self.close_button.grab_focus()
        if result.ran and not self.reloaded:
            self.reload()


def nothing_to_free(points: list[dict]) -> str:
    """Why no cleanup choice is offered."""
    if len(points) < 2:
        return _("Only the newest restore point is left, and it always stays.")
    if newest_whole(points) < 1:
        return _("The oldest restore point stays: the newer ones may not start.")
    return _("The older restore points are in use until the next restart.")


class CleanupDialog(Adw.Dialog):
    """How many restore points should stay. `choices` are the numbers of the
    oldest ones to remove; `remove` gets the names of the chosen ones."""

    def __init__(
        self,
        points: list[dict],
        choices: list[int],
        zone: GLib.TimeZone,
        remove: Callable[[list[str]], None],
    ) -> None:
        super().__init__(title=_("Free up space"), content_width=680)
        # Oldest first, the order the count grouped them in.
        self.points = points
        self.choices = choices
        self.remove = remove
        self.chosen = 0
        # By the newest restore point each choice removes: what it frees.
        self.amounts: dict[str, tuple[Gtk.Box, Gtk.Label]] = {}
        self.checks: dict[int, Gtk.CheckButton] = {}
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
        self.reassurance = label("", "note-text")
        texts.append(self.reassurance)
        intro.append(texts)
        column.append(intro)
        self.counting = Note(
            _(
                "Counting how much space each restore point frees. This can "
                "take a few minutes."
            )
        )
        column.append(self.counting)
        self.uncounted = Note(
            _(
                "The space of the restore points was not counted; open this "
                "window again to count it."
            )
        )
        column.append(self.uncounted)
        rows = Gtk.ListBox(
            css_classes=["boxed-list", "cleanup"], selection_mode=Gtk.SelectionMode.NONE
        )
        # The choice that frees most first, where the eye starts.
        for removed in reversed(choices):
            rows.append(self.choice_row(removed, zone))
        column.append(rows)

        cancel = Gtk.Button(
            label=_("Cancel"), css_classes=["pill"], action_name="window.close"
        )
        self.remove_button = Gtk.Button(css_classes=["pill", "destructive-action"])
        self.remove_button.connect("clicked", interface.weakly(self.confirmed))
        buttons = Gtk.Box(
            spacing=12,
            homogeneous=True,
            margin_bottom=20,
            margin_start=28,
            margin_end=28,
        )
        buttons.append(cancel)
        buttons.append(self.remove_button)
        view = Adw.ToolbarView(content=column)
        view.add_top_bar(Adw.HeaderBar())
        view.add_bottom_bar(buttons)
        self.set_child(view)

    def choice_row(self, removed: int, zone: GLib.TimeZone) -> Gtk.Widget:
        kept = len(self.points) - removed
        first = date(local(self.points[0]["created"], zone))
        last = date(local(self.points[removed - 1]["created"], zone))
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
            group=next(iter(self.checks.values()), None), valign=Gtk.Align.CENTER
        )
        check.connect("toggled", interface.weakly(self.picked), removed)
        self.checks[removed] = check
        row = Adw.ActionRow(title=title, subtitle=subtitle, activatable_widget=check)
        row.add_prefix(check)
        amount = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        size = label("", "freed-number", wrap=False, xalign=1)
        amount.append(size)
        # TRANSLATORS: under a size in the cleanup choices, "24 GB / freed".
        amount.append(label(_("freed"), "freed-word", wrap=False, xalign=1))
        row.add_suffix(amount)
        self.amounts[self.points[removed - 1]["name"]] = (amount, size)
        return row

    def choose(self, space: SpaceCount) -> None:
        """Marks the choice keeping the most restore points that still frees at
        least half of what the largest one does; before the count, the most."""
        freed = {
            removed: space.with_older.get(self.points[removed - 1]["name"], 0)
            for removed in self.choices
        }
        most = freed[self.choices[-1]]
        chosen = next(k for k in self.choices if freed[k] >= most / 2)
        self.checks[chosen].set_active(True)

    def picked(self, check: Gtk.CheckButton, removed: int) -> None:
        if not check.get_active():
            return
        self.chosen = removed
        if any(point["home"] for point in self.points[:removed]):
            self.reassurance.set_label(
                _(
                    "Older copies of the system and of personal folders are "
                    "removed. The files you use now are not touched."
                )
            )
        else:
            self.reassurance.set_label(
                _(
                    "Only older copies of the system are removed. Your own files "
                    "are not touched."
                )
            )
        self.remove_button.set_label(
            ngettext("Remove %d restore point", "Remove %d restore points", removed)
            % removed
        )

    def show_space(self, space: SpaceCount, counting: bool) -> None:
        for name, (amount, size) in self.amounts.items():
            frees = space.with_older.get(name)
            size.set_label(GLib.format_size(frees or 0))
            amount.set_visible(frees is not None)
        self.counting.set_visible(counting and not space.with_older)
        self.uncounted.set_visible(not counting and not space.with_older)

    def confirmed(self, *_args: object) -> None:
        self.close()
        self.remove([point["name"] for point in self.points[: self.chosen]])
