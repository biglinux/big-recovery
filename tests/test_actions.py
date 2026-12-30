"""What System Recovery changes in the person's own settings, and the order it
offers kernels in."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gi

gi.require_version("Gdk", "4.0")
from big_recovery import actions
from big_recovery.desktop import BIGDESKTOP


class TestActions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_newest_kernel_first(self):
        for release in ("6.9.12-1", "6.18.3-1", "6.18.12-1", "7.1.0-big"):
            (self.root / release).mkdir()
            (self.root / release / "vmlinuz").touch()
        (self.root / "extramodules").mkdir()  # no kernel in it
        self.assertEqual(
            [release for release, _running in actions.kernels(self.root)],
            ["7.1.0-big", "6.18.12-1", "6.18.3-1", "6.9.12-1"],
        )

    def test_display_settings_reset(self):
        kept = self.root / "kept"
        kept.mkdir()
        (kept / "file").touch()
        saved, folder, link = (self.root / n for n in ("saved", "folder", "link"))
        saved.touch()
        folder.mkdir()
        (folder / "screen").touch()
        link.symlink_to(kept)
        files = {BIGDESKTOP: (saved, folder, link, self.root / "missing")}
        settings = {BIGDESKTOP: (("touch", str(self.root / "ran")),)}
        with (
            mock.patch.object(actions, "DISPLAY_FILES", files),
            mock.patch.object(actions, "DISPLAY_SETTINGS", settings),
        ):
            actions.reset_display(BIGDESKTOP)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["kept", "ran"])
        self.assertTrue((kept / "file").exists())
