"""The root helper's refusals and the exact commands it runs, in a sandbox
holding fixture /boot, /usr/lib/modules and pacman database, with recording
stubs for the programs it calls."""

import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

LIB = Path(__file__).resolve().parent.parent / "big-recovery/usr/lib/big-recovery"
HELPER = LIB / "root-helper"
UUID = "13def7cf-03d2-4c33-b2c6-56d292b22a54"
GRUB_CFG = f"""\
menuentry 'BigLinux' $menuentry_id_option 'gnulinux-simple-{UUID}' {{
}}
submenu 'Advanced options for BigLinux' $menuentry_id_option 'gnulinux-advanced-{UUID}' {{
\tmenuentry 'BigLinux (Kernel: 6.18.63-3-MANJARO x64)' $menuentry_id_option 'gnulinux-6.18.63-3-MANJARO x64-advanced-{UUID}' {{
\t}}
\tmenuentry 'BigLinux (Kernel: 6.1.0-1 x64)' $menuentry_id_option 'gnulinux-6.1.0-1 x64-advanced-{UUID}' {{
\t}}
}}
menuentry 'BigLinux (Safe graphics)' $menuentry_id_option 'safe-graphics-gnulinux-simple-{UUID}' {{
}}
"""
STUB = '#!/bin/sh\nprintf "%s\\n" "$(basename "$0") $*" >> "$CALLS"\n'


@unittest.skipUnless(shutil.which("bwrap"), "needs bwrap")
class TestRootHelper(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        root = Path(self.dir.name)
        self.boot, self.modules, self.pacman, self.stubs = (
            root / n for n in ("boot", "modules", "pacman", "stubs")
        )
        for d in (self.boot / "grub", self.modules, self.pacman, self.stubs):
            d.mkdir(parents=True)
        (self.boot / "grub/grub.cfg").write_text(GRUB_CFG)
        for release in ("6.18.63-3-MANJARO", "6.1.0-1"):
            (self.modules / release).mkdir()
            (self.modules / release / "vmlinuz").touch()
        self.calls = root / "calls"
        for name in (
            "pacman",
            "grub-reboot",
            "journalctl",
            "systemd-run",
            "mkinitcpio",
            "update-grub",
        ):
            (self.stubs / name).write_text(STUB)
            (self.stubs / name).chmod(0o755)
        # The state systemctl reports for auto-unlock-pacman.service.
        self.keyring_state = "inactive"

    def tearDown(self):
        self.dir.cleanup()

    def run_helper(self, *args, hold_lock=False, before=""):
        active = 0 if self.keyring_state == "active" else 3
        systemctl = (
            f"{STUB}"
            f'case "$*" in *ActiveState*) echo {self.keyring_state} ;; esac\n'
            f"exit {active}\n"
        )
        (self.stubs / "systemctl").write_text(systemctl)
        (self.stubs / "systemctl").chmod(0o755)
        command = f'"{HELPER}" "$@"'
        if hold_lock:
            command = f"exec 3< /var/lib/pacman/db.lck; {command}"
        command = before + command
        result = subprocess.run(
            ["bwrap", "--ro-bind", "/", "/", "--overlay-src", "/usr/lib", "--tmp-overlay", "/usr/lib",
             "--ro-bind", LIB, "/usr/lib/big-recovery", "--dev", "/dev", "--proc", "/proc",
             "--tmpfs", "/tmp", "--tmpfs", "/run/lock", "--bind", self.boot, "/boot",
             "--bind", self.modules, "/usr/lib/modules",
             "--bind", self.pacman, "/var/lib/pacman",
             "--bind", self.dir.name, self.dir.name,
             "--setenv", "PATH", f"{self.stubs}:/usr/bin",
             "--setenv", "CALLS", str(self.calls),
             "--unshare-all", "--die-with-parent",
             "bash", "-c", command, "helper", *args],
            capture_output=True, encoding="utf-8", check=False,
        )  # fmt: skip
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        return result.returncode, calls

    def test_refusals(self):
        for args in (
            [],
            ["rm"],
            ["free-space", "home"],
            ["next-boot-kernel"],
            ["next-boot-kernel", "../../etc"],
            ["next-boot-kernel", "-x"],
            ["next-boot-kernel", "6.18*"],
            ["next-boot-kernel", "a\nb"],
            ["next-boot-kernel", "9.9.9"],
        ):
            with self.subTest(args=args):
                status, calls = self.run_helper(*args)
                self.assertEqual(status, 2)
                self.assertFalse([c for c in calls if not c.startswith("systemctl")])

    def test_kernel_entry_is_the_submenu_path(self):
        status, calls = self.run_helper("next-boot-kernel", "6.1.0-1")
        self.assertEqual(status, 0)
        self.assertEqual(
            calls[-1],
            f"grub-reboot gnulinux-advanced-{UUID}>"
            f"gnulinux-6.1.0-1 x64-advanced-{UUID}",
        )

    def test_safe_graphics_entry(self):
        status, calls = self.run_helper("next-boot-safe-graphics")
        self.assertEqual(
            (status, calls[-1]),
            (0, f"grub-reboot safe-graphics-gnulinux-simple-{UUID}"),
        )

    def test_kernel_prefix_is_not_another_kernel(self):
        cfg = self.boot / "grub/grub.cfg"
        cfg.write_text(
            cfg.read_text().replace("6.1.0-1 x64", "6.1.0-1-rt x64", 1)
            + f"menuentry 'k' $menuentry_id_option 'gnulinux-6.1.0-1 x64-advanced-{UUID}' {{\n}}\n"
        )
        status, calls = self.run_helper("next-boot-kernel", "6.1.0-1")
        entry = f"gnulinux-advanced-{UUID}>gnulinux-6.1.0-1 x64-advanced-{UUID}"
        self.assertEqual((status, calls[-1]), (0, f"grub-reboot {entry}"))

    def test_top_level_kernel_entry_without_submenu(self):
        cfg = self.boot / "grub/grub.cfg"
        cfg.write_text(
            cfg.read_text().replace(f"'gnulinux-advanced-{UUID}'", "'other'")
        )
        status, calls = self.run_helper("next-boot-kernel", "6.1.0-1")
        self.assertEqual(
            (status, calls[-1]),
            (0, f"grub-reboot gnulinux-6.1.0-1 x64-advanced-{UUID}"),
        )

    def test_update_finished_after_stale_lock(self):
        """What the interrupted update never ran runs even when pacman fails."""
        (self.pacman / "db.lck").touch()
        run = f'{STUB}while [ "$1" != sh ]; do shift; done\nexec "$@"\n'
        (self.stubs / "systemd-run").write_text(run)
        (self.stubs / "pacman").write_text(f"{STUB}exit 1\n")
        status, calls = self.run_helper("finish-update")
        self.assertEqual(status, 1)
        self.assertFalse((self.pacman / "db.lck").exists())
        self.assertEqual(
            [c for c in calls if c.startswith(("pacman", "mkinitcpio", "update"))],
            ["pacman -Syu --noconfirm", "mkinitcpio -P", "update-grub "],
        )

    def test_keyring_rebuild_keeps_its_lock(self):
        (self.pacman / "db.lck").touch()
        # A oneshot unit at work reads "activating", and is-active exits 3.
        self.keyring_state = "activating"
        status, _calls = self.run_helper("finish-update")
        self.assertEqual(status, 3)
        self.assertTrue((self.pacman / "db.lck").exists())

    def test_concurrent_run_keeps_lock(self):
        (self.pacman / "db.lck").touch()
        # big-free-space's command holds the shared guard meanwhile.
        status, _calls = self.run_helper(
            "finish-update",
            before="exec 7>/run/lock/big-recovery-pacman-unlock.lock; flock 7; "
            "exec timeout 2 ",
        )
        self.assertEqual(status, 124)
        self.assertTrue((self.pacman / "db.lck").exists())
