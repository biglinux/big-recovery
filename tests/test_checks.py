"""System Recovery's checks that read the running system."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class InterruptedUpdate(unittest.TestCase):
    STARTED = (
        "[2026-12-27T09:58:12-0300] [PACMAN] Running 'pacman -Syu'\n"
        "[2026-12-27T10:00:05-0300] [ALPM] transaction started\n"
        "[2026-12-27T10:00:07-0300] [ALPM] upgraded gtk4 (1:4.24.1-1 -> 1:4.24.2-1)\n"
    )
    COMPLETED = "[2026-12-27T10:01:00-0300] [ALPM] transaction completed\n"
    FAILED = "[2026-12-27T10:01:00-0300] [ALPM] transaction failed\n"

    def _update(self, log: str | None, lock_age: str | None = None):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(checks, "_package_manager_running", lambda: False),
        ):
            log_file, lock = Path(tmp) / "pacman.log", Path(tmp) / "db.lck"
            if log is not None:
                log_file.write_text(log, encoding="utf-8")
            if lock_age:
                lock.touch()
                if lock_age == "before this start":
                    os.utime(lock, (0, checks.boot_time() - 60))
            return checks.update(log_file, lock)

    def test_log(self):
        for name, log, stopped in (
            ("stopped", self.STARTED, True),
            ("completed", self.STARTED + self.COMPLETED, False),
            ("failed before a change", self.STARTED + self.FAILED, False),
            ("one more, stopped", self.STARTED + self.COMPLETED + self.STARTED, True),
            ("empty", "", False),
            ("missing", None, False),
        ):
            with self.subTest(name):
                finding = self._update(log)
                self.assertEqual(finding is not None, stopped)
                if finding:
                    self.assertTrue(finding.detail["interrupted"])
                    started = finding.detail["started"].format_iso8601()
                    self.assertEqual(started, "2026-12-27T10:00:05-03")

    def test_lock_left_behind(self):
        finished = self.STARTED + self.COMPLETED
        finding = self._update(finished, "before this start")
        self.assertIsNotNone(finding)
        self.assertFalse(finding.detail["interrupted"])
        self.assertIsNone(self._update(finished, "now"))
