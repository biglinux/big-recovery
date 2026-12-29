"""What takes the disk and what the recommended cleanup removes, all read
without a password; and the person's own part of the cleanup, which needs
none."""

import errno
import os
import re
import shutil
import stat
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("GioUnix", "2.0")
from gi.repository import GioUnix, GLib

PACKAGE_CACHE = Path("/var/cache/pacman/pkg")
PACMAN_LOCAL = Path("/var/lib/pacman/local")
JOURNAL = Path("/var/log/journal")
HOME = Path.home()
USER_CACHE = Path(GLib.get_user_cache_dir())
TRASH = Path(GLib.get_user_data_dir()) / "Trash"
PACKAGE_SUFFIX = re.compile(r"-(x86_64|any|i686|aarch64)\.pkg\.tar\.[a-z0-9]+$")
JOURNAL_KEEP_SECONDS = 7 * 24 * 3600
# kept: the same limits as big-recovery's disk check, which opens this
# program when the disk is below them.
LOW_SPACE_BYTES = 3 * 1024**3
LOW_SPACE_FRACTION = 0.05


@dataclass(frozen=True)
class Entry:
    """One item of a folder and the bytes it takes on the disk."""

    path: Path
    size: int
    folder: bool


@dataclass(frozen=True)
class Cleanup:
    """What the cleanup can remove, wherever it is, and how much of the
    temporary files and the trash is on the system's disk."""

    packages: int
    journal: int
    cache: int
    trash: int
    trash_folders: list[Path]
    cache_here: int
    trash_here: int
    # The home folder's own trash, which its size includes.
    home_trash: int
    home_here: bool


def tree_size(path: Path, cancelled: threading.Event | None = None) -> int:
    """Bytes allocated under path, staying on its filesystem, without following
    links and counting a file with several hard links once; unreadable parts
    count 0. Once cancelled is set it returns at the next folder, and what it
    returns means nothing."""
    try:
        top = os.lstat(path)
    except OSError:
        return 0
    total = top.st_blocks * 512
    seen: set[int] = set()
    pending = [os.fspath(path)] if stat.S_ISDIR(top.st_mode) else []
    while pending:
        if cancelled is not None and cancelled.is_set():
            return 0
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if info.st_dev != top.st_dev:
                continue
            if stat.S_ISDIR(info.st_mode):
                pending.append(entry.path)
            elif info.st_nlink > 1:
                if info.st_ino in seen:
                    continue
                seen.add(info.st_ino)
            total += info.st_blocks * 512
    return total


def folder_sizes(
    folder: Path, cancelled: threading.Event, known: dict[Path, int] | None = None
) -> list[Entry]:
    """The items of a folder on its own filesystem, largest first; empty when
    cancelled. A folder in known takes that size instead of being read again."""
    try:
        device = folder.stat().st_dev
        children = list(os.scandir(folder))
    except OSError:
        return []
    entries = []
    for child in children:
        try:
            info = child.stat(follow_symlinks=False)
        except OSError:
            continue
        if info.st_dev != device:
            continue
        path = Path(child.path)
        if not stat.S_ISDIR(info.st_mode):
            entries.append(Entry(path, info.st_blocks * 512, False))
            continue
        size = known.get(path) if known else None
        if size is None:
            size = tree_size(path, cancelled)
        if cancelled.is_set():
            return []
        entries.append(Entry(path, size, True))
    entries.sort(key=lambda e: e.size, reverse=True)
    return entries


def removable_package_cache(
    cache: Path = PACKAGE_CACHE, local: Path = PACMAN_LOCAL
) -> int:
    """Bytes of cached packages that are not the installed version (pacman -Sc)."""
    try:
        installed = {entry.name for entry in local.iterdir()}
        files = list(cache.iterdir())
    except OSError:
        return 0
    total = 0
    for file in files:
        stem = PACKAGE_SUFFIX.sub("", file.name)
        if stem == file.name or stem in installed:
            continue
        try:
            total += file.stat().st_size
        except OSError:
            continue
    return total


def old_journal(journal: Path = JOURNAL, now: float | None = None) -> int:
    """Bytes of archived journal files older than the 7 days the vacuum keeps."""
    now = now or time.time()
    total = 0
    for file in journal.glob("*/*@*.journal*"):
        try:
            info = file.stat()
        except OSError:
            continue
        if now - info.st_mtime > JOURNAL_KEEP_SECONDS:
            total += info.st_size
    return total


def device(path: Path) -> str:
    """The device a path is mounted from: one for every subvolume of a btrfs."""
    entry, _time = GioUnix.MountEntry.for_(str(path))
    return entry.get_device_path() if entry else str(path)


def free_space(paths: list[Path]) -> int:
    """Free bytes on the disks holding paths, each disk counted once."""
    disks = {device(path): path for path in paths if path.exists()}
    return sum(shutil.disk_usage(path).free for path in disks.values())


def trash_folders(
    home_trash: Path = TRASH, mounts: list[Path] | None = None
) -> list[Path]:
    """The person's trash folders: the home one, and on each writable drive the
    two the freedesktop.org trash specification names."""
    if mounts is None:
        entries, _time = GioUnix.mount_entries_get()
        mounts = [
            Path(e.get_mount_path())
            for e in entries
            if e.get_device_path().startswith("/dev/") and not e.is_readonly()
        ]
    uid = os.getuid()
    candidates = [home_trash]
    for top in mounts:
        candidates.append(top / f".Trash-{uid}")
        try:
            shared = (top / ".Trash").lstat()
        except OSError:
            continue
        # A shared .Trash counts only as a real sticky folder, never a link.
        if stat.S_ISDIR(shared.st_mode) and shared.st_mode & stat.S_ISVTX:
            candidates.append(top / ".Trash" / str(uid))
    found = []
    # The same folder can be mounted at several places.
    seen = set()
    for folder in candidates:
        try:
            info = folder.lstat()
        except OSError:
            continue
        key = (info.st_dev, info.st_ino)
        if stat.S_ISDIR(info.st_mode) and info.st_uid == uid and key not in seen:
            seen.add(key)
            found.append(folder)
    return found


def measure_cleanup(root: Path = Path("/")) -> Cleanup:
    """The sizes the cleanup and the trash show, without reading the rest of
    the home folder."""
    here = device(root)
    cache = tree_size(USER_CACHE)
    folders = trash_folders()
    trash = trash_here = home_trash = 0
    for folder in folders:
        size = tree_size(folder)
        trash += size
        if device(folder) == here:
            trash_here += size
        if folder == TRASH and TRASH.resolve().is_relative_to(HOME.resolve()):
            home_trash = size
    return Cleanup(
        packages=removable_package_cache(),
        journal=old_journal(),
        cache=cache,
        trash=trash,
        trash_folders=folders,
        cache_here=cache if device(USER_CACHE) == here else 0,
        trash_here=trash_here,
        home_trash=home_trash,
        home_here=device(HOME) == here,
    )


def files_size(home: list[Entry], cleanup: Cleanup) -> int:
    """The person's files on the system's disk: the home folder without its
    temporary files and trash."""
    if not cleanup.home_here:
        return 0
    files = sum(e.size for e in home if e.path != USER_CACHE) - cleanup.home_trash
    return max(0, files)


def low_space(total: int, free: int) -> bool:
    return free < LOW_SPACE_BYTES or free < total * LOW_SPACE_FRACTION


def empty_dir(path: Path) -> None:
    """Delete what a directory holds, keeping the directory itself. What a
    running program writes into it meanwhile stays: this window's own
    renderer refills its shader cache while the cache is emptied."""

    def written_meanwhile(_function: object, _path: str, error: BaseException) -> None:
        if not (
            isinstance(error, OSError)
            and error.errno in (errno.ENOENT, errno.ENOTEMPTY)
        ):
            raise error

    # A trash folder on another drive can link anywhere; only its own
    # directory is emptied.
    if not path.is_dir(follow_symlinks=False):
        return
    folder = path.resolve()
    entries, _time = GioUnix.mount_entries_get()
    mounts = [Path(entry.get_mount_path()) for entry in entries]
    for entry in path.iterdir():
        # What is mounted in there, such as a cloud drive, is not this folder's.
        if any(mount.is_relative_to(folder / entry.name) for mount in mounts):
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, onexc=written_meanwhile)
        else:
            entry.unlink(missing_ok=True)


def empty_trash(folders: list[Path]) -> None:
    for folder in folders:
        empty_dir(folder / "files")
        empty_dir(folder / "info")
