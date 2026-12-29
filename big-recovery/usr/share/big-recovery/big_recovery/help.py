"""The page to ask for help from a phone, which works when this computer's
browser and password wallet do not, and the computer's report to send along."""

from __future__ import annotations

import gettext
import shutil
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from big_recovery.widgets import label, named_button, page, stacking
from big_recovery_kit import commands, interface

_ = gettext.gettext


def qr_code(text: str) -> Gtk.Widget | None:
    """A link as a QR code for a phone camera; None without python-qrcode."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_L)
    code.add_data(text)
    code.make(fit=True)
    matrix = code.get_matrix()
    module = 4

    def draw(_area: Gtk.DrawingArea, cr, _width: int, _height: int) -> None:
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.set_source_rgb(0, 0, 0)
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    cr.rectangle(x * module, y * module, module, module)
        cr.fill()

    side = len(matrix) * module
    area = Gtk.DrawingArea(
        content_width=side,
        content_height=side,
        halign=Gtk.Align.START,
        valign=Gtk.Align.START,
        accessible_role=Gtk.AccessibleRole.IMG,
        css_classes=["help-qr"],
    )
    area.set_draw_func(draw)
    area.update_property(
        [Gtk.AccessibleProperty.LABEL],
        [_("Square code with the summary, for a phone camera")],
    )
    return area


def help_page(window: Gtk.Window) -> Adw.NavigationPage:
    contacts = [
        contact_card(window, title, url, note)
        for title, url, note in (
            (
                _("BigLinux forum"),
                "https://forum.biglinux.com.br",
                _("Create a topic telling what happened. The answers stay saved."),
            ),
            (
                _("Telegram group"),
                "https://t.me/biglinux",
                _("Talk with the community in real time. Good for quick questions."),
            ),
        )
    ]
    top = Gtk.Box(spacing=16, homogeneous=True)
    for card in contacts:
        top.append(card)
    tell = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["help-box"]
    )
    tell.append(label(_("What to tell"), "help-box-title"))
    for line in (
        _("1. What you did before the problem (for example: updated and turned off)."),
        _("2. What appears on the screen after you log in."),
        _("3. The link to the computer's report."),
    ):
        tell.append(label(line, "help-box-text"))
    report = ReportCard(window)
    bottom = Gtk.Box(spacing=16, homogeneous=True)
    bottom.append(tell)
    bottom.append(report)
    return page(
        _("Ask for help"),
        label(
            _(
                "Use your phone: it does not depend on this computer and works even "
                "if this one has no internet."
            ),
            "tile-text",
        ),
        top,
        bottom,
        breakpoints=stacking([top, bottom], [*contacts, report]),
    )


def contact_card(window: Gtk.Window, title: str, url: str, note: str) -> Gtk.Box:
    card = Gtk.Box(spacing=20, css_classes=["help-box", "help-card"], hexpand=True)
    if code := qr_code(url):
        card.append(code)
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
    texts.append(label(title, "help-box-title"))
    texts.append(label(_("Point the phone's camera, or type:"), "help-box-text"))
    texts.append(label(url.removeprefix("https://"), "help-url", wrap=False))
    texts.append(label(note, "help-box-text", chars=30))
    action = _("Open in this computer's browser")
    browser = named_button(action, f"{action}: {title}", "ghost")
    browser.set_halign(Gtk.Align.START)
    browser.set_margin_top(6)
    browser.connect(
        "clicked", lambda *_: Gtk.UriLauncher.new(url).launch(window, None, None)
    )
    texts.append(browser)
    card.append(texts)
    return card


def run_report(args: list[str], done: Callable[[commands.Result], None]) -> None:
    if shutil.which("big-hardware-info"):
        commands.run(["big-hardware-info", *args], done)
    else:
        done(commands.Result(-1, "", _("Big Hardware Info is not installed.")))


class ReportCard(Gtk.Box):
    """The computer's report: a link to it, or a file."""

    def __init__(self, window: Gtk.Window) -> None:
        super().__init__(spacing=16, css_classes=["help-box"])
        self.window = window
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        texts.append(label(_("Computer report"), "help-box-title"))
        texts.append(
            label(
                _("Without serial numbers, MAC or IP addresses."),
                "help-box-text",
                chars=40,
            )
        )
        self.link = label("", "help-url", wrap=False, selectable=True, visible=False)
        texts.append(self.link)
        self.create = named_button(
            _("Create the report link"), _("Create the report link"), "primary"
        )
        self.create.connect("clicked", interface.weakly(self.ask_to_send))
        save = named_button(
            _("Save to a file"), _("Save the report to a file"), "ghost"
        )
        save.connect("clicked", interface.weakly(self.ask_where_to_save))
        self.waiting = Adw.Spinner(width_request=20, height_request=20, visible=False)
        buttons = Gtk.Box(spacing=8)
        buttons.append(self.create)
        buttons.append(save)
        buttons.append(self.waiting)
        texts.append(buttons)
        self.saved = label(_("Report saved."), "help-box-text", visible=False)
        texts.append(self.saved)
        self.append(texts)
        self.code = Gtk.Box(valign=Gtk.Align.CENTER)
        self.append(self.code)

    def fail(self, message: str) -> None:
        interface.show_failure(self.window, message)

    def ask_to_send(self, _button: Gtk.Button) -> None:
        """The report goes to a service on the internet: only once the person
        knows where and for how long."""
        dialog = Adw.AlertDialog(
            heading=_("Send the report to filebin.net?"),
            body=_(
                "filebin.net is a public service on the internet: anyone with "
                "the link can open the report, and the service deletes it after "
                "6 days."
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("show", _("Only show it"))
        dialog.add_response("send", _("Send"))
        dialog.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")
        dialog.connect("response::send", lambda *_: self.send())
        dialog.connect("response::show", lambda *_: self.show_report())
        dialog.present(self.window)

    def send(self) -> None:
        self.create.set_sensitive(False)
        self.waiting.set_visible(True)
        run_report(["--upload-report"], self.sent)

    def sent(self, result: commands.Result) -> None:
        self.create.set_sensitive(True)
        self.waiting.set_visible(False)
        url = result.out.strip()
        if not (result.ok and url):
            self.fail(result.message or _("The report could not be sent."))
            return
        self.link.set_label(url.removeprefix("https://"))
        self.link.set_visible(True)
        if old := self.code.get_first_child():
            self.code.remove(old)
        if code := qr_code(url):
            self.code.append(code)

    def show_report(self) -> None:
        folder = Path(GLib.get_user_cache_dir()) / "big-recovery"
        folder.mkdir(exist_ok=True)
        path = folder / "big-hardware-info.html"

        def made(result: commands.Result) -> None:
            if not result.ok:
                self.fail(result.message or _("The report could not be made."))
                return
            Gtk.FileLauncher.new(Gio.File.new_for_path(str(path))).launch(
                self.window, None, None
            )

        run_report(["--save-report", str(path)], made)

    def ask_where_to_save(self, _button: Gtk.Button) -> None:
        def chosen(dialog: Gtk.FileDialog, answer: Gio.AsyncResult) -> None:
            try:
                path = dialog.save_finish(answer).get_path()
            except GLib.Error:
                return  # the person cancelled the dialog
            self.saved.set_visible(False)
            run_report(["--save-report", path], self.report_saved)

        Gtk.FileDialog(initial_name="big-hardware-info.html").save(
            self.window, None, chosen
        )

    def report_saved(self, result: commands.Result) -> None:
        if not result.ok:
            self.fail(result.message or _("The report could not be saved."))
            return
        self.saved.set_visible(True)
        self.saved.announce(
            self.saved.get_label(), Gtk.AccessibleAnnouncementPriority.MEDIUM
        )
