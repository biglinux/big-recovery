"""What Free Up Space measures and removes, against temporary directories;
sizes are checked against du, which owns the meaning of allocated space."""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

TREE = (
    Path(__file__).resolve().parent.parent / "big-free-space/usr/share/big-free-space"
)
from big_free_space import space
from big_recovery_kit.low_space import low_space


def du(path: Path) -> int:
    """Allocated bytes as du counts them: one filesystem, links not followed,
    hard links once."""
    out = subprocess.run(
        ["du", "-sxB1", str(path)], capture_output=True, check=True, encoding="utf-8"
    ).stdout
    return int(out.split()[0])


class TestSizes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tree = self.root / "tree"
        (self.tree / "a/b").mkdir(parents=True)
        (self.tree / "a/one.bin").write_bytes(os.urandom(200_000))
        (self.tree / "a/b/two.bin").write_bytes(os.urandom(50_000))
        (self.tree / "small.txt").write_text("x", encoding="utf-8")
        os.link(self.tree / "a/one.bin", self.tree / "a/b/one-again.bin")
        outside = self.root / "outside.bin"
        outside.write_bytes(os.urandom(500_000))
        (self.tree / "link").symlink_to(outside)

    def test_tree_size_matches_du(self):
        self.assertEqual(space.tree_size(self.tree), du(self.tree))

    def test_folder_sizes_match_du(self):
        entries = space.folder_sizes(self.tree, threading.Event())
        expected = [
            ("a", du(self.tree / "a"), True),
            ("small.txt", du(self.tree / "small.txt"), False),
            ("link", du(self.tree / "link"), False),
        ]
        self.assertEqual(
            [(e.path.name, e.size, e.folder) for e in entries],
            sorted(expected, key=lambda item: item[1], reverse=True),
        )

    def test_known_size_reused(self):
        entries = space.folder_sizes(self.tree, threading.Event(), {self.tree / "a": 7})
        self.assertEqual([e.size for e in entries if e.path.name == "a"], [7])

    def test_cancelled_returns_nothing(self):
        cancelled = threading.Event()
        cancelled.set()
        self.assertEqual(space.folder_sizes(self.tree, cancelled), [])

    def test_missing_path_counts_zero(self):
        self.assertEqual(space.tree_size(self.root / "missing"), 0)

    @unittest.skipUnless(shutil.which("bwrap"), "needs bwrap")
    def test_other_filesystem_skipped(self):
        """A filesystem mounted inside the tree is not counted."""
        # Without the folder: the mount hides it, and on ext4 it takes a block.
        expected = du(self.tree)
        (self.tree / "mnt").mkdir()
        probe = (
            "import os, sys; sys.path.insert(0, sys.argv[1]);"
            "from pathlib import Path; from big_free_space import space;"
            "tree = Path(sys.argv[2]);"
            "(tree / 'mnt/big.bin').write_bytes(os.urandom(1_000_000));"
            "print(space.tree_size(tree))"
        )
        result = subprocess.run(
            ["bwrap", "--dev-bind", "/", "/", "--tmpfs", str(self.tree / "mnt"),
             "--unshare-all", "--die-with-parent", "--new-session",
             sys.executable, "-I", "-c", probe, str(TREE), str(self.tree)],
            capture_output=True, check=True, encoding="utf-8",
        )  # fmt: skip
        self.assertEqual(int(result.stdout), expected)


class TestCleanupSizes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_package_cache_keeps_installed(self):
        cache, local = self.root / "pkg", self.root / "local"
        cache.mkdir()
        (local / "foo-1.0-1").mkdir(parents=True)
        for name, size in (
            ("foo-1.0-1-x86_64.pkg.tar.zst", 1000),  # installed: kept
            ("foo-0.9-1-x86_64.pkg.tar.zst", 300),  # older version
            ("bar-2-1-any.pkg.tar.xz", 70),  # not installed
            ("foo-0.9-1-x86_64.pkg.tar.zst.sig", 5),  # not a package
        ):
            (cache / name).write_bytes(b"x" * size)
        # 300 + 70, by hand: what pacman -Sc with KeepInstalled removes.
        self.assertEqual(space.removable_package_cache(cache, local), 370)

    def test_journal_older_than_week(self):
        machine = self.root / "journal/machine"
        machine.mkdir(parents=True)
        now = time.time()
        for name, size, age_days in (
            ("system@a-1.journal", 400, 8),  # archived, old
            ("user-1000@b-2.journal~", 20, 30),  # archived after a crash, old
            ("system@c-3.journal", 9000, 2),  # archived, recent
            ("system.journal", 8000, 30),  # in use: never vacuumed
        ):
            file = machine / name
            file.write_bytes(b"x" * size)
            stamp = now - age_days * 24 * 3600
            os.utime(file, (stamp, stamp))
        self.assertEqual(space.old_journal(self.root / "journal", now), 420)

    def test_files_without_cache_trash(self):
        entries = [
            space.Entry(space.USER_CACHE, 500, True),
            space.Entry(space.HOME / "Photos", 900, True),
            space.Entry(space.HOME / ".local", 300, True),
        ]
        cleanup = space.Cleanup(
            packages=0,
            journal=0,
            cache=500,
            trash=100,
            trash_folders=[],
            cache_here=500,
            trash_here=100,
            home_trash=100,
            home_here=True,
        )
        # 900 + 300 - 100: the home folder without its cache and its trash.
        self.assertEqual(space.files_size(entries, cleanup), 1100)
        elsewhere = space.Cleanup(**{**vars(cleanup), "home_here": False})
        self.assertEqual(space.files_size(entries, elsewhere), 0)


class TestTrash(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.uid = os.getuid()

    def test_trash_folders_follow_specification(self):
        home = self.root / "home-trash"
        home.mkdir()
        own = self.root / "drive1"
        (own / f".Trash-{self.uid}").mkdir(parents=True)
        shared = self.root / "drive2"
        (shared / ".Trash" / str(self.uid)).mkdir(parents=True)
        (shared / ".Trash").chmod(0o1755)
        unsticky = self.root / "drive3"
        (unsticky / ".Trash" / str(self.uid)).mkdir(parents=True)
        linked = self.root / "drive4"
        linked.mkdir()
        (linked / ".Trash").symlink_to(shared / ".Trash")
        empty = self.root / "drive5"
        empty.mkdir()
        # own twice: the same drive mounted at two places counts once.
        found = space.trash_folders(home, [own, shared, unsticky, linked, empty, own])
        self.assertEqual(
            found,
            [home, own / f".Trash-{self.uid}", shared / ".Trash" / str(self.uid)],
        )

    def test_empty_trash_keeps_folders(self):
        folder = self.root / "Trash"
        for part in ("files/dir", "info"):
            (folder / part).mkdir(parents=True)
        for name in ("files/dir/a", "files/b", "info/b.trashinfo"):
            (folder / name).write_text("x", encoding="utf-8")
        space.empty_trash([folder])
        self.assertEqual(
            sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")),
            ["files", "info"],
        )

    def test_empty_trash_leaves_a_linked_folder_alone(self):
        # A drive's trash whose files folder links elsewhere, crafted or
        # left by a sync tool, must not empty the folder it points to.
        elsewhere = self.root / "home"
        elsewhere.mkdir()
        (elsewhere / "document").write_text("x", encoding="utf-8")
        folder = self.root / ".Trash-1000"
        folder.mkdir()
        (folder / "files").symlink_to(elsewhere)
        (folder / "info").symlink_to(elsewhere)
        space.empty_trash([folder])
        self.assertTrue((elsewhere / "document").exists())


class TestLowSpace(unittest.TestCase):
    def test_low_space_limits(self):
        gib = 1024**3
        for total, free, low in (
            (100 * gib, 2 * gib, True),  # under both limits
            (40 * gib, 3 * gib - 1, True),  # under 3 GiB
            (100 * gib, 4 * gib, True),  # under 5 %
            (100 * gib, 6 * gib, False),
            (40 * gib, 3 * gib, False),
        ):
            with self.subTest(total=total, free=free):
                self.assertEqual(low_space(total, free), low)
