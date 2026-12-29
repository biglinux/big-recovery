"""big-free-space, the command pkexec runs as root: the words it refuses and
the exact commands it runs, in a sandbox holding a fixture pacman database,
with recording stubs for the programs it calls."""

import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT / "big-free-space/usr"
LIB = ROOT / "big-recovery/usr/lib/big-recovery"
COMMAND = TREE / "bin/big-free-space"
POLICY = TREE / "share/polkit-1/actions/br.com.biglinux.free-space.policy.in"
STUB = '#!/bin/sh\nprintf "%s\\n" "$(basename "$0") $*" >> "$CALLS"\n'


@unittest.skipUnless(shutil.which("bwrap"), "needs bwrap")
class TestFreeSpaceCommand(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory()))
        self.pacman, self.stubs = self.dir / "pacman", self.dir / "stubs"
        self.run_lock = self.dir / "run-lock"
        for d in (self.pacman, self.stubs, self.run_lock):
            d.mkdir()
        self.calls = self.dir / "calls"
        for name in ("pacman", "journalctl"):
            (self.stubs / name).write_text(STUB)
            (self.stubs / name).chmod(0o755)
        # The state systemctl reports for auto-unlock-pacman.service.
        self.keyring_state = "inactive"
        # Its queued start job, empty when none.
        self.keyring_job = ""

    def run_command(self, *args, hold_lock=False, pkexec_uid="1000", before=""):
        """The status, the stub calls other than systemctl, and stderr."""
        (self.stubs / "systemctl").write_text(
            f'{STUB}case "$*" in *ActiveState*) echo {self.keyring_state} ;;'
            f" *Job*) echo {self.keyring_job} ;; esac\n"
        )
        (self.stubs / "systemctl").chmod(0o755)
        command = f'"{COMMAND}" "$@"'
        if hold_lock:
            command = f"exec 3< /var/lib/pacman/db.lck; {command}"
        command = before + command
        uid = ["--setenv", "PKEXEC_UID", pkexec_uid] if pkexec_uid else []
        result = subprocess.run(
            ["bwrap", "--ro-bind", "/", "/", "--overlay-src", "/usr/lib", "--tmp-overlay", "/usr/lib",
             "--ro-bind", LIB, "/usr/lib/big-recovery", "--dev", "/dev", "--proc", "/proc",
             "--tmpfs", "/tmp", "--bind", self.run_lock, "/run/lock", "--bind", self.pacman, "/var/lib/pacman",
             "--bind", self.dir, self.dir,
             "--unsetenv", "PKEXEC_UID", *uid,
             "--setenv", "PATH", f"{self.stubs}:/usr/bin",
             "--setenv", "CALLS", str(self.calls),
             "--unshare-all", "--die-with-parent", "--new-session",
             "bash", "-c", command, "command", *args],
            capture_output=True, encoding="utf-8", check=False,
        )  # fmt: skip
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        calls = [c for c in calls if not c.startswith("systemctl")]
        return result.returncode, calls, result.stderr

    def test_unknown_words_refused(self):
        """Guards: security refusal: only the fixed words reach root."""
        for args in (
            [],
            [""],
            ["home"],
            ["rm"],
            ["-x"],
            ["--", "packages"],
            ["--help"],
            ["PACKAGES"],
            ["packages;rm"],
            ["journal\nrm"],
            ["packages*"],
            ["../journal"],
            # A good word before a bad one does not run either.
            ["journal", "home"],
            ["packages", "journal", "cache"],
        ):
            with self.subTest(args=args):
                status, calls, _err = self.run_command(*args)
                self.assertEqual(status, 2)
                self.assertEqual(calls, [])

    def test_without_pkexec_refused(self):
        for uid in ("", "root", "1000;x"):
            with self.subTest(uid=uid):
                status, calls, _err = self.run_command("journal", pkexec_uid=uid)
                self.assertEqual(status, 2)
                self.assertEqual(calls, [])

    def test_unknown_word_printed_escaped(self):
        status, _calls, err = self.run_command("a\x1b]0;x\x07b")
        self.assertEqual(status, 2)
        self.assertNotIn("\x1b", err)

    def test_each_word_runs_command(self):
        status, calls, _err = self.run_command("journal", "packages")
        self.assertEqual(status, 0)
        self.assertEqual(
            calls, ["journalctl --vacuum-time=7d", "pacman -Sc --noconfirm"]
        )

    def test_stale_lock_removed_first(self):
        (self.pacman / "db.lck").touch()
        status, calls, _err = self.run_command("packages")
        self.assertEqual(status, 0)
        self.assertFalse((self.pacman / "db.lck").exists())
        self.assertEqual(calls, ["pacman -Sc --noconfirm"])

    def test_lock_in_use_kept(self):
        (self.pacman / "db.lck").touch()
        status, calls, _err = self.run_command("packages", hold_lock=True)
        self.assertEqual(status, 3)
        self.assertTrue((self.pacman / "db.lck").exists())
        self.assertEqual(calls, [])

    def test_concurrent_run_keeps_lock(self):
        (self.pacman / "db.lck").touch()
        # Another run holds the guard between its check and the pacman it
        # starts, so this one waits instead of taking that lock for stale.
        status, calls, _err = self.run_command(
            "packages",
            before="exec 7>/run/lock/big-recovery-pacman-unlock.lock; flock 7; "
            "exec timeout 2 ",
        )
        self.assertEqual(status, 124)
        self.assertTrue((self.pacman / "db.lck").exists())
        self.assertEqual(calls, [])

    def test_guard_only_root_opens(self):
        status, _calls, _err = self.run_command("packages", before="umask 000; ")
        self.assertEqual(status, 0)
        guard = self.run_lock / "big-recovery-pacman-unlock.lock"
        self.assertEqual(guard.stat().st_mode & 0o777, 0o600)

    def test_queued_keyring_rebuild_keeps_lock(self):
        (self.pacman / "db.lck").touch()
        # A start job still waiting in the queue: the unit reads "inactive".
        self.keyring_job = "1234"
        status, calls, _err = self.run_command("packages")
        self.assertEqual(status, 3)
        self.assertTrue((self.pacman / "db.lck").exists())
        self.assertEqual(calls, [])

    def test_keyring_rebuild_keeps_lock(self):
        (self.pacman / "db.lck").touch()
        # A oneshot unit at work reads "activating".
        self.keyring_state = "activating"
        status, calls, _err = self.run_command("packages")
        self.assertEqual(status, 3)
        self.assertTrue((self.pacman / "db.lck").exists())
        self.assertEqual(calls, [])

    def test_failure_stops_next_word(self):
        (self.stubs / "journalctl").write_text(f"{STUB}exit 1\n")
        status, calls, _err = self.run_command("journal", "packages")
        self.assertNotEqual(status, 0)
        self.assertEqual(calls, ["journalctl --vacuum-time=7d"])


class TestPolicy(unittest.TestCase):
    def test_admin_password_for_command(self):
        action = ET.parse(POLICY).getroot().find("action")
        self.assertEqual(action.get("id"), "br.com.biglinux.free-space")
        annotate = action.find("annotate[@key='org.freedesktop.policykit.exec.path']")
        self.assertEqual(annotate.text, "/usr/bin/big-free-space")
        defaults = {d.tag: d.text for d in action.find("defaults")}
        self.assertEqual(
            defaults,
            {
                "allow_any": "no",
                "allow_inactive": "no",
                "allow_active": "auth_admin",
            },
        )
