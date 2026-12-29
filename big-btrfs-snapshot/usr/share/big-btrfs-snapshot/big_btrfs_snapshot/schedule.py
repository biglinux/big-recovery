"""The restore points made automatically: what the schedule means in words, and
the page that changes it."""

import gettext
from collections.abc import Callable

from gi.repository import Gtk

from big_btrfs_snapshot.widgets import art, label
from big_recovery_kit import interface

_ = gettext.gettext
ngettext = gettext.ngettext

LEVELS = ("boot", "hourly", "daily", "weekly", "monthly")
# Hours between two restore points of each kind the clock makes.
EVERY = {"hourly": 1, "daily": 24, "weekly": 7 * 24, "monthly": 30 * 24}


def schedule_text(enabled: dict[str, bool], pamac: dict | None) -> str:
    """What makes restore points, in one sentence."""
    names = {
        "boot": _("at startup"),
        "hourly": _("every hour"),
        "daily": _("every day"),
        "weekly": _("every week"),
        "monthly": _("every month"),
    }
    parts = [names[level] for level in LEVELS if enabled[level]]
    if pamac and pamac["enabled"]:
        parts.append(_("before every update"))
    if not parts:
        return _("No restore points are made by themselves")
    # TRANSLATORS: %s lists when, e.g. "every day, before every update".
    return _("Automatic: %s") % ", ".join(parts)


def keep_text(level: str, count: int) -> str:
    """What keeping count restore points of a kind means."""
    match level:
        case "hourly":
            text = ngettext(
                "Keeps %(count)d: back up to %(count)d hour",
                "Keeps %(count)d: back up to %(count)d hours",
                count,
            )
        case "daily":
            text = ngettext(
                "Keeps %(count)d: back up to %(count)d day",
                "Keeps %(count)d: back up to %(count)d days",
                count,
            )
        case "weekly":
            text = ngettext(
                "Keeps %(count)d: back up to %(count)d week",
                "Keeps %(count)d: back up to %(count)d weeks",
                count,
            )
        case "monthly":
            text = ngettext(
                "Keeps %(count)d: back up to %(count)d month",
                "Keeps %(count)d: back up to %(count)d months",
                count,
            )
        case _:
            startups = ngettext(
                "Keeps the last %d startup", "Keeps the last %d startups", count
            )
            return startups % count
    return text % {"count": count}


def reach_text(enabled: dict[str, bool], keep: dict[str, int]) -> str:
    """How far back the schedule reaches, from the kind that reaches furthest."""
    reaching = [level for level in EVERY if enabled[level]]
    if reaching:
        level = max(reaching, key=lambda lv: EVERY[lv] * keep[lv])
    elif enabled["boot"]:
        level = "boot"
    else:
        return _("No restore points on a schedule")
    count = keep[level]
    match level:
        case "hourly":
            text = ngettext(
                "You can go back up to %d hour", "You can go back up to %d hours", count
            )
        case "daily":
            text = ngettext(
                "You can go back up to %d day", "You can go back up to %d days", count
            )
        case "weekly":
            text = ngettext(
                "You can go back up to %d week", "You can go back up to %d weeks", count
            )
        case "monthly":
            text = ngettext(
                "You can go back up to %d month",
                "You can go back up to %d months",
                count,
            )
        case _:
            text = ngettext(
                "You can go back up to %d startup",
                "You can go back up to %d startups",
                count,
            )
    return text % count


class SettingsPage(Gtk.Box):
    """The settings, each change noted in `changes` by the tool's words."""

    def __init__(
        self, settings: dict, pamac: dict | None, changes: dict[str, str]
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.enabled = dict(settings["enabled"])
        self.keep = dict(settings["keep"])
        self.changes = changes
        self.reach = label("", "reach-title")
        intro = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["reach-card"]
        )
        intro.append(self.reach)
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
        self.append(intro)
        self.append(label(_("Your files"), "section", margin_top=8))
        self.append(self.home_card(settings["home"]))
        self.append(label(_("Automatic restore points"), "section", margin_top=8))
        cards = Gtk.FlowBox(
            homogeneous=True,
            max_children_per_line=2,
            selection_mode=Gtk.SelectionMode.NONE,
            column_spacing=12,
            row_spacing=12,
        )
        if pamac:
            cards.append(self.update_card(pamac))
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
            keep = self.keep[level]
            cards.append(
                KindCard(
                    level,
                    title,
                    text,
                    icon,
                    self.enabled[level],
                    keep,
                    # A larger count kept in Timeshift's settings stays reachable.
                    max(99, keep),
                    lambda count, lv=level: keep_text(lv, count),
                    interface.weakly(self.kind_changed),
                )
            )
        self.append(cards)
        self.show_reach()

    def show_reach(self) -> None:
        self.reach.set_label(reach_text(self.enabled, self.keep))

    def kind_changed(self, kind: str, on: bool, count: int) -> None:
        self.changes[kind] = "yes" if on else "no"
        self.changes[f"{kind}-keep"] = str(count)
        self.enabled[kind] = on
        self.keep[kind] = count
        self.show_reach()

    def home_card(self, on: bool) -> Gtk.Widget:
        card = Gtk.Box(spacing=14, css_classes=["kind-card"])
        card.append(art("files.svg", 40))
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        title = _("Include my files (/home)")
        texts.append(label(title, "kind-title"))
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
        card.append(texts)
        switch = Gtk.Switch(active=on, valign=Gtk.Align.CENTER)
        switch.update_property([Gtk.AccessibleProperty.LABEL], [title])
        switch.connect("notify::active", interface.weakly(self.home_changed))
        card.append(switch)
        return card

    def home_changed(self, switch: Gtk.Switch, _property: object) -> None:
        self.changes["home"] = "yes" if switch.get_active() else "no"

    def update_card(self, pamac: dict) -> Gtk.Widget:
        def hint(count: int) -> str:
            keeps = (
                ngettext("Keeps the last %d update", "Keeps the last %d updates", count)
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

        return KindCard(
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
            hint,
            interface.weakly(self.kind_changed),
        )


class KindCard(Gtk.Box):
    """One kind of automatic restore point: on or off, and how many to keep,
    `most` at most. `hint` says what a number means; `changed` hears each change
    as the kind, whether it is on, and the number."""

    def __init__(
        self,
        kind: str,
        title: str,
        text: str,
        icon: str,
        on: bool,
        count: int,
        most: int,
        hint: Callable[[int], str],
        changed: Callable[[str, bool, int], None],
    ) -> None:
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["kind-card"]
        )
        self.kind = kind
        self.count = count
        self.most = most
        self.hint = hint
        self.changed = changed
        head = Gtk.Box(spacing=12)
        head.append(art(icon, 40))
        titles = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        titles.append(label(title, "kind-title", max_width_chars=24))
        titles.append(label(text, "kind-text", max_width_chars=24))
        head.append(titles)
        self.switch = Gtk.Switch(active=on, valign=Gtk.Align.START)
        self.switch.update_property([Gtk.AccessibleProperty.LABEL], [title])
        head.append(self.switch)
        self.append(head)

        # The row takes the height the tallest card in the row leaves, its
        # contents centered in it.
        foot = Gtk.Box(spacing=8, css_classes=["kind-foot"], sensitive=on, vexpand=True)
        self.meaning = label(
            "", "kind-hint", hexpand=True, max_width_chars=20, valign=Gtk.Align.CENTER
        )
        self.fewer = Gtk.Button(
            icon_name="list-remove-symbolic",
            css_classes=["circular", "flat"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Keep fewer"),
        )
        self.number = Gtk.Label(width_chars=2, css_classes=["numeric", "heading"])
        self.more = Gtk.Button(
            icon_name="list-add-symbolic",
            css_classes=["circular", "flat"],
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Keep more"),
        )
        for widget in (self.meaning, self.fewer, self.number, self.more):
            foot.append(widget)
        self.append(foot)
        self.show_count()
        self.fewer.connect("clicked", interface.weakly(self.step), -1)
        self.more.connect("clicked", interface.weakly(self.step), 1)
        self.switch.bind_property("active", foot, "sensitive")
        self.switch.connect("notify::active", interface.weakly(self.tell))

    def show_count(self) -> None:
        self.number.set_label(str(self.count))
        self.meaning.set_label(self.hint(self.count))
        self.fewer.set_sensitive(self.count > 1)
        self.more.set_sensitive(self.count < self.most)

    def step(self, _button: Gtk.Button, delta: int) -> None:
        # Pamac's own settings accept more than the tool does.
        self.count = min(self.most, self.count + delta)
        self.show_count()
        self.tell()

    def tell(self, *_args: object) -> None:
        self.changed(self.kind, self.switch.get_active(), self.count)
