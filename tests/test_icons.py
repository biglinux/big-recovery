"""Every symbolic icon the windows name is drawn in GNOME's icon theme and Plasma's."""

import re
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

ROOT = Path(__file__).parents[1]


def drawn(theme: str, name: str) -> bool:
    """Whether the theme or GTK itself has the icon. One another program left in
    hicolor is not on every computer."""
    icons = Gtk.IconTheme(theme_name=theme, search_path=["/usr/share/icons"])
    direction = Gtk.TextDirection.LTR
    found = icons.lookup_icon(name, None, 16, 1, direction, Gtk.IconLookupFlags(0))
    file = found.get_file().get_uri()
    return file.endswith(f"/{name}.svg") and "/hicolor/" not in file


class TestIcons(unittest.TestCase):
    def test_icons_in_every_theme(self):
        used = {
            name
            for source in ROOT.glob("big-*/usr/share/big-*/**/*.py")
            for name in re.findall(r'"([a-z0-9-]+-symbolic)"', source.read_text())
        }
        self.assertTrue(used)
        for theme in ("Adwaita", "breeze"):
            with self.subTest(theme=theme):
                self.assertEqual([n for n in sorted(used) if not drawn(theme, n)], [])


if __name__ == "__main__":
    unittest.main()
