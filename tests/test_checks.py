"""System Recovery's checks that read the running system."""

import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parent.parent / "big-recovery/usr/share/big-recovery"
sys.path.insert(0, str(TREE))

from big_recovery import checks


class PackageManagerRunning(unittest.TestCase):
    def _proc(self, root: Path, *names: str) -> Path:
        for pid, name in enumerate(names, start=100):
            (root / str(pid)).mkdir()
            (root / str(pid) / "comm").write_text(name + "\n", encoding="utf-8")
        (root / "self").mkdir()
        return root

    def test_package_managers_seen(self):
        # An update in progress is not an interrupted one.
        for name in ("pacman", "pamac-broker", "pamac-daemon", "packagekitd"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                proc = self._proc(Path(tmp), "systemd", name)
                self.assertTrue(checks._package_manager_running(proc))

    def test_other_programs_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._proc(Path(tmp), "systemd", "pamac-tray", "kwin_wayland")
            self.assertFalse(checks._package_manager_running(proc))


if __name__ == "__main__":
    unittest.main()
