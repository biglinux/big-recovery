"""The page that explains restore points."""

import gettext

from gi.repository import Adw, Gtk

from big_btrfs_snapshot.widgets import art, label

_ = gettext.gettext


def explanation() -> Gtk.Widget:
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
            _("Before every update and at the times you choose. Or with “Create now”."),
        ),
        (
            2,
            "problem.svg",
            _("Something went wrong?"),
            _("For example after an update: choose a moment when the computer worked."),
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
    return body
