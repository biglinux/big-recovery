"""Small widgets the pages and dialogs of the window share."""

from pathlib import Path

from gi.repository import Gtk

ART = Path(__file__).parent.parent / "art"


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


class Note(Gtk.Box):
    """A hidden information card."""

    def __init__(self, text: str = "") -> None:
        super().__init__(spacing=10, css_classes=["note"], visible=False)
        self.append(
            Gtk.Image(
                icon_name="dialog-information-symbolic",
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        self.text = label(text, "note-text", hexpand=True)
        self.append(self.text)

    def say(self, text: str) -> None:
        self.text.set_label(text)
        self.set_visible(True)
        self.announce(text, Gtk.AccessibleAnnouncementPriority.MEDIUM)
