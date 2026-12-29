"""Emptying a directory: what a running program writes into it meanwhile and
what is mounted inside it stay, any other failure is reported."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = (
    Path(__file__).resolve().parent.parent / "big-free-space/usr/share/big-free-space"
)
sys.path.insert(0, str(TREE))

from big_free_space.space import empty_dir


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

    @unittest.skipUnless(shutil.which("bwrap"), "needs bwrap")
    def test_mounted_folder_kept(self):
        """A bind mount has the device of the folder around it."""
        other = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (other / "document").write_bytes(b"x")
        mounted = self.root / "deep" / "mounted"
        mounted.mkdir(parents=True)
        probe = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "from pathlib import Path; from big_free_space.space import empty_dir;"
            "empty_dir(Path(sys.argv[2]))"
        )
        subprocess.run(
            ["bwrap", "--dev-bind", "/", "/", "--bind", str(other), str(mounted),
             "--unshare-all", "--die-with-parent", "--new-session",
             sys.executable, "-I", "-c", probe, str(TREE), str(self.root)],
            capture_output=True, check=True, encoding="utf-8",
        )  # fmt: skip
        self.assertTrue((other / "document").exists())
        self.assertEqual([p.name for p in self.root.iterdir()], ["deep"])


if __name__ == "__main__":
    unittest.main()
