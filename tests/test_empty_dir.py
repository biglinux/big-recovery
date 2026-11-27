"""Emptying a directory that a running program writes into: what it writes
meanwhile stays, any other failure is reported."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent / "big-recovery/usr/share/big-recovery"),
)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from big_recovery.actions import empty_dir


class TestEmptyDir(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "old.bin").write_bytes(b"x")
        (self.root / "shader").mkdir()
        (self.root / "shader" / "a").write_bytes(b"x")

    def test_refilled_directory_kept(self):
        real_rmdir = os.rmdir

        def refill(path, *args, **kwargs):
            if Path(path).name == "shader":
                (self.root / "shader" / "new").write_bytes(b"x")
            return real_rmdir(path, *args, **kwargs)

        with mock.patch("os.rmdir", refill):
            empty_dir(self.root)
        self.assertEqual(
            sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")),
            ["shader", "shader/new"],
        )

    def test_other_failure_raised(self):
        locked = self.root / "shader"
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        if os.access(locked, os.W_OK):
            self.skipTest("running as root ignores directory permissions")
        with self.assertRaises(PermissionError):
            empty_dir(self.root)


if __name__ == "__main__":
    unittest.main()
