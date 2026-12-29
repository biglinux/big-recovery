"""The dialog that goes back to a restore point."""

import gettext
from collections.abc import Callable

from gi.repository import Adw, GLib, GObject, Gtk

from big_btrfs_snapshot.points import date_time, when
from big_btrfs_snapshot.tool import run
from big_btrfs_snapshot.widgets import ART, label
from big_recovery_kit import commands, interface

_ = gettext.gettext


def restore_notes(result: commands.Result) -> str:
    """What a restore left to do. Its hooks say it on stdout, in lines named
    for their package; stderr is the tool's own."""
    hooks = (
        line
        for line in result.out.splitlines()
        if line.startswith("grub-btrfs-timeshift: ")
    )
    own = (
        line.removeprefix("big-btrfs-snapshot: ")
        for line in result.message.splitlines()
    )
    return "\n\n".join([*hooks, *own])


class RestoreDialog(Adw.Dialog):
    """Says what going back to the restore point does and runs it; `device` is
    the disk of another installed system. `done` gets the result, unless the
    password was cancelled: the dialog then stays."""

    def __init__(
        self,
        point: dict,
        moment: GLib.DateTime,
        restore_home: bool,
        device: str | None,
        done: Callable[[commands.Result], None],
    ) -> None:
        super().__init__(content_width=560)
        self.point = point
        self.device = device
        self.done = done
        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_start=28,
            margin_end=28,
            margin_bottom=24,
        )
        body.append(self.picture(moment))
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
        self.home = Gtk.Switch(valign=Gtk.Align.CENTER, active=restore_home)
        if point["home"]:
            body.append(self.home_choice())
        self.cancel = Gtk.Button(
            label=_("Cancel"), css_classes=["pill"], action_name="window.close"
        )
        self.apply = Gtk.Button(
            label=_("Apply"), css_classes=["pill", "suggested-action"]
        )
        self.apply.connect("clicked", interface.weakly(self.start))
        buttons = Gtk.Box(spacing=12, homogeneous=True, margin_top=8)
        buttons.append(self.cancel)
        buttons.append(self.apply)
        body.append(buttons)
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(
                child=body,
                propagate_natural_height=True,
                hscrollbar_policy=Gtk.PolicyType.NEVER,
            )
        )
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_child(view)

    def picture(self, moment: GLib.DateTime) -> Gtk.Widget:
        """The restore point and the system as it is now, each named under it."""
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
        then = when(moment)
        # Translated dates can be longer than the picture's half: they wrap.
        for text in (then[:1].upper() + then[1:], _("Now")):
            names.append(
                label(text, "art-label", xalign=0.5, justify=Gtk.Justification.CENTER)
            )
        overlay = Gtk.Overlay(child=picture)
        overlay.add_overlay(names)
        overlay.set_measure_overlay(names, True)
        return Adw.Clamp(maximum_size=260, tightening_threshold=260, child=overlay)

    def home_choice(self) -> Gtk.Widget:
        choice = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["home-choice"]
        )
        title = _("Also bring back my files")
        top = Gtk.Box(spacing=10)
        top.append(label(title, hexpand=True, valign=Gtk.Align.CENTER))
        top.append(self.home)
        self.home.update_property([Gtk.AccessibleProperty.LABEL], [title])
        choice.append(top)
        kept = label(
            _("The files as they are now are kept in a restore point"), "point-text"
        )
        # The sentence holds only while /home is going back.
        self.home.bind_property(
            "active", kept, "visible", GObject.BindingFlags.SYNC_CREATE
        )
        choice.append(kept)
        return choice

    def start(self, *_args: object) -> None:
        self.apply.set_sensitive(False)
        self.cancel.set_sensitive(False)
        self.apply.set_child(Adw.Spinner())
        args = ["restore", self.point["name"]]
        if self.point["home"]:
            args.append("--home" if self.home.get_active() else "--no-home")
        if self.device:
            args += ["--device", self.device]
        run(args, self.restored, other_system=self.device is not None)

    def restored(self, result: commands.Result) -> None:
        if result.cancelled:
            self.apply.set_label(_("Apply"))
            self.apply.set_sensitive(True)
            self.cancel.set_sensitive(True)
            return
        self.close()
        self.done(result)
