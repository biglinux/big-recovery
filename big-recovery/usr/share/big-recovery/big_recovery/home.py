"""The home page: the checks and what they found, in the order to fix it, the
ways to say what is wrong, and the tools."""

from __future__ import annotations

import gettext
import shutil
import threading
from collections.abc import Callable
from typing import NamedTuple

from gi.repository import Adw, GLib, Gtk

from big_recovery import checks
from big_recovery.widgets import (
    adaptive,
    art_card,
    label,
    named_button,
    pairs,
    stacking,
)

_ = gettext.gettext
ngettext = gettext.ngettext

# The checks in the order their fixes come: an update needs room and a
# connection; the video driver comes last.
FIX_ORDER = ("disk", "network", "update", "video")


class Entry(NamedTuple):
    """One thing to choose on the page: its picture, its words, what it opens."""

    picture: str
    title: str
    text: str
    run: Callable[[], None]


class CheckCard(Gtk.Box):
    """One check: a spinner while it runs, then what it found."""

    def __init__(self, icon: str, name: str) -> None:
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["check"]
        )
        self.top = Gtk.Box(spacing=8)
        self.top.append(Gtk.Image(icon_name=icon, css_classes=["check-kind"]))
        self.top.append(label(name, "check-name", wrap=False))
        self.top.append(Gtk.Box(hexpand=True))
        self.mark: Gtk.Widget = Adw.Spinner(width_request=16, height_request=16)
        self.top.append(self.mark)
        self.result = label(_("Checking…"), "check-result")
        self.fix: Gtk.Button | None = None
        self.append(self.top)
        self.append(self.result)

    def show_mark(self, mark: Gtk.Widget) -> None:
        self.top.remove(self.mark)
        self.top.append(mark)
        self.mark = mark

    def show_ok(self, fact: str) -> None:
        self.show_mark(
            Gtk.Image(icon_name="emblem-ok-symbolic", css_classes=["check-ok"])
        )
        self.result.set_label(fact)

    def show_problem(
        self, number: int, text: str, fix: str, run: Callable[[], None], waits_for: str
    ) -> None:
        """The problem, its place in the order and the button that fixes it,
        which cannot be pressed while the fix waits for another."""
        self.add_css_class("found")
        self.show_mark(Gtk.Label(label=str(number), css_classes=["check-number"]))
        self.result.set_label(f"{text}\n{waits_for}" if waits_for else text)
        if self.fix:
            self.remove(self.fix)
        self.fix = named_button(fix, f"{fix}: {text}", "primary")
        self.fix.set_halign(Gtk.Align.START)
        self.fix.set_sensitive(not waits_for)
        self.fix.connect("clicked", lambda *_: run())
        self.append(self.fix)


def fact_text(kind: str, fact) -> str:
    """What a check that found no problem says."""
    if kind == "disk":
        return _("%(free)s free of %(total)s") % {
            "free": GLib.format_size(fact.free),
            "total": GLib.format_size(fact.total),
        }
    if kind == "update":
        return _("The last one finished")
    if kind == "network":
        return {
            "802-3-ethernet": _("Connected by cable"),
            "802-11-wireless": _("Connected to Wi-Fi"),
        }.get(fact, _("Connected"))
    if fact:
        return _("Driver in use: %s") % fact
    return _("No problem seen")


def problem_text(finding: checks.Finding) -> tuple[str, str]:
    """What is wrong, and the text of the button that fixes it."""
    detail = finding.detail
    if finding.kind == "disk":
        text = _("Only %(free)s free of %(total)s") % {
            "free": GLib.format_size(detail["free"]),
            "total": GLib.format_size(detail["total"]),
        }
        return text, _("Free space")
    if finding.kind == "network":
        return _("No connection"), _("Connect")
    if finding.kind == "update":
        started = detail.get("started")
        if detail["interrupted"] and started:
            text = _("Stopped halfway on %s") % started.to_local().format("%x %H:%M")
        else:
            text = _("Stopped halfway")
        return text, _("Continue the update")
    if detail["safe_video"]:
        return _("Drawn without the video card driver (safe mode)"), _("See options")
    return _("The video card driver did not start"), _("See options")


def tool_button(tool: Entry) -> Gtk.Button:
    button = Gtk.Button(css_classes=["flat", "tool"], tooltip_text=tool.text)
    content = Gtk.Box(spacing=12)
    content.append(Gtk.Image(icon_name=tool.picture, css_classes=["tool-icon"]))
    content.append(label(tool.title, "tool-title"))
    button.set_child(content)
    button.update_property([Gtk.AccessibleProperty.LABEL], [tool.title])
    button.update_property([Gtk.AccessibleProperty.DESCRIPTION], [tool.text])
    button.connect("clicked", lambda *_: tool.run())
    return button


class HomePage(Adw.NavigationPage):
    """Everything on it can be used at once: the cards of the checks fill in as
    each one finishes. `fixes` has what fixes each kind of problem, `ways` four
    entries and `tools` up to eight; `connected` hears the connection's type."""

    def __init__(
        self,
        fixes: dict[str, Callable[[], None]],
        ways: tuple[Entry, ...],
        tools: tuple[Entry, ...],
        connected: Callable[[str], None],
    ) -> None:
        super().__init__(title=_("System Recovery"), tag="home")
        self.fixes = fixes
        self.connected = connected
        self.findings: list[checks.Finding] = []
        self.pending = 0
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            margin_top=24,
            margin_bottom=24,
            margin_start=56,
            margin_end=56,
            valign=Gtk.Align.CENTER,
        )
        self.heading = label(_("Checking the computer…"), "home-title")
        self.order = label("", "home-subtitle", visible=False)
        column.append(self.heading)
        column.append(self.order)
        self.cards = {
            "disk": CheckCard("drive-harddisk-symbolic", _("Disk space")),
            "update": CheckCard("software-update-available-symbolic", _("Update")),
            "network": CheckCard("network-wired-symbolic", _("Internet")),
            "video": CheckCard("video-display-symbolic", _("Video card")),
        }
        checks_row, checks_pairs = pairs(list(self.cards.values()))
        checks_row.set_margin_top(12)
        column.append(checks_row)
        self.ways_heading = label(
            _("What is happening?"), "home-heading", margin_top=28, margin_bottom=12
        )
        column.append(self.ways_heading)
        ways_row, ways_pairs = pairs([art_card(*way) for way in ways])
        column.append(ways_row)
        column.append(
            label(_("Tools"), "home-tools", wrap=False, margin_top=28, margin_bottom=6)
        )
        tools_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tool_rows = [Gtk.Box(spacing=16, homogeneous=True) for _row in range(2)]
        for row in tool_rows:
            tools_box.append(row)
        for index, tool in enumerate(tools):
            tool_rows[index // 4].append(tool_button(tool))
        # The free place keeps the second row's columns as wide as the first's.
        tool_rows[1].append(Gtk.Box())
        column.append(tools_box)
        scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=Adw.Clamp(maximum_size=1280, tightening_threshold=1280, child=column),
        )
        medium, narrow = stacking(
            [checks_row, ways_row], [*checks_pairs, *ways_pairs, *tool_rows]
        )
        for side in ("margin-start", "margin-end"):
            narrow.add_setter(column, side, 20)
        self.set_child(adaptive(scroller, (medium, narrow)))

    def run_checks(self) -> None:
        """Each check on its own thread."""
        measures = {
            "disk": lambda: (checks.disk(), shutil.disk_usage("/")),
            "update": lambda: (checks.update(), None),
            "network": lambda: (checks.network(), checks.connection_type()),
            "video": lambda: (checks.video(), checks.video_driver()),
        }
        self.pending = len(measures)
        for kind, measure in measures.items():
            threading.Thread(
                target=lambda k=kind, m=measure: GLib.idle_add(
                    self.check_done, k, *m()
                ),
                daemon=True,
            ).start()

    def has(self, kind: str) -> bool:
        return any(finding.kind == kind for finding in self.findings)

    def check_done(self, kind: str, finding: checks.Finding | None, fact) -> None:
        if self.get_root() is None:
            return  # another home page took this one's place
        if finding:
            self.findings.append(finding)
            self.findings.sort(key=lambda f: FIX_ORDER.index(f.kind))
            self.show_problems()
        else:
            self.cards[kind].show_ok(fact_text(kind, fact))
        if kind == "network":
            self.connected(fact)
        self.pending -= 1
        if self.pending == 0:
            self.show_outcome()

    def show_problems(self) -> None:
        """Each problem again: its number and what it waits for change with
        every finding."""
        for number, finding in enumerate(self.findings, start=1):
            text, fix = problem_text(finding)
            waits_for = ""
            # An update needs room and a connection.
            if finding.kind == "update" and self.has("disk"):
                waits_for = _("Free space before continuing.")
            elif finding.kind == "update" and self.has("network"):
                waits_for = _("Connect to the internet first.")
            self.cards[finding.kind].show_problem(
                number, text, fix, self.fixes[finding.kind], waits_for
            )

    def show_outcome(self) -> None:
        count = len(self.findings)
        if not count:
            self.heading.set_label(_("The check found no problems."))
            return
        self.heading.set_label(
            ngettext("%d problem found", "%d problems found", count) % count
        )
        self.ways_heading.set_label(_("Is something else happening?"))
        if self.has("disk") and self.has("update"):
            self.order.set_label(
                _(
                    "Fix them in the order of the numbers: without free space, the "
                    "update cannot finish."
                )
            )
            self.order.set_visible(True)
