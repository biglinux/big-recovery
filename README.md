# big-recovery

System Recovery: a full-screen screen, started from the login screen, for a
computer whose desktop no longer starts. It finds what is wrong (a full disk,
no internet, an interrupted update, a video driver that did not start), lists
it in the order the fixes need, and offers one page per fix. KDE, GNOME and
BigDesktop are supported; the tools it opens (network settings, files,
terminal) are those of the desktop the person logged in to last.

## Layout

- `big-recovery/usr/lib/big-recovery/session`: the login session
  (`usr/share/wayland-sessions/big-recovery.desktop`). It starts the last
  desktop's compositor (KWin, Mutter or big-compositor) from a clean
  configuration with big-recovery alone; closing big-recovery ends it. A
  compositor that fails at once is tried again drawn in software, then
  replaced by labwc drawn in software. Where the compositor offers layer
  shell panels (all but Mutter), the bottom bar is one, so maximized windows
  leave it free.
- `big-recovery/usr/share/big-recovery/big_recovery/`: the GTK 4 and
  libadwaita program. `checks.py` reads what is wrong without changing
  anything, `desktop.py` finds the last desktop and its tools, `actions.py`
  does the changes, `window.py` is the interface.
- `big-recovery/usr/lib/big-recovery/root-helper`: the few changes that need
  root, through pkexec (`br.com.biglinux.recovery.policy`). Each action is
  fixed; the update runs as a system service outside the session, with
  shutdown blocked, so it finishes even if the session ends.

Plasma Login's BigLinux theme opens this session from its Repair button; the
other login screens list it as "System Recovery".

## big-btrfs-snapshot

`big-btrfs-snapshot/usr/bin/big-btrfs-snapshot` takes, lists, prunes and
restores restore points of a btrfs system in Timeshift's layout
(`timeshift-btrfs/snapshots/<date>/@` with its `info.json`), which Timeshift,
Pamac and grub-btrfs also read, so snapshots taken by any of them keep working.
It is bash on purpose: a restore is needed most after an update went wrong,
and such an update can break Python while bash, coreutils and btrfs-progs keep
working, also on the live system (`--device`).

Where Timeshift already takes restore points of the btrfs (btrfs mode with a
schedule on), Timeshift keeps doing so, and a change made in the window goes
to Timeshift's settings. Everywhere else `big-btrfs-snapshot.timer` runs the
schedule in `/etc/big-btrfs-snapshot.conf`: one restore point a day, keeping
five, until the person changes it. `big-btrfs-snapshot settings` prints the
schedule and who runs it. Pamac's own snapshots
(those with a `pamac.json`) and snapshots with a comment are never pruned:
Pamac keeps its own, and `set update=yes|no update-keep=N` changes that
through `pamac config` where Pamac has the `SnapshotEnabled` setting.

A system in the middle of a package change may not start, so this tool takes no
restore point while pacman's lock exists; the schedule tries again an hour
later. One with the lock inside, taken by an older version or by Timeshift,
counts neither as the day's nor toward the number kept, and `restore` warns that
its system may not start. A record that an interrupted restore left without a
system does not count either.

Started from a live system, the window (`big-btrfs-snapshot-gtk`, in the
Control Center) lists the systems installed on the computer's btrfs disks that
have restore points (`big-btrfs-snapshot systems`) and restores the one chosen
with `--device`. pkexec reaches another system's disk only through
`/usr/lib/big-btrfs-snapshot/other-system`, whose polkit action asks for the
password every time, so the answer kept for the usual action never reaches it.
Restore points are taken and removed by the installed system itself; from the
live system the window only restores.

`sizes` counts what removing each restore point frees, alone and with every
older one, without btrfs quotas, which stall the system while a restore point is
removed. `/usr/lib/big-btrfs-snapshot/restore-point-sizes` reads the trees of
all subvolumes from the disk and skips the parts they share; it gives no figures
during a balance or with metadata in RAID5 or RAID6. Restore points share most
of what they hold, so removing one frees little of it and the figures do not add
up. The window's "Free up space" offers to keep the newest few, from those
figures once they are counted, and never removes the newest one that holds a
whole system. A hard disk takes a while to read, so a count holds up nothing
else: restore points are taken, removed and restored meanwhile, and one that
loses a restore point starts over with those left. The count of the running
system is kept in `/var/cache/big-btrfs-snapshot/sizes.json`: the window shows
it at once and counts again when it misses a restore point or is a day old.

## big-free-space

Free Up Space (`big-free-space-gtk`) shows the system's disk as a ring, with
everything measured without a password. System Recovery opens it from its
disk check and its tools.

- The recommended cleanup removes what programs create again: the cached
  packages that are not the installed version (`pacman -Sc`), `~/.cache`, and
  system records older than 7 days.
- Old restore points (opened in Restore Points) and the trash of every drive
  are listed apart; the trash is emptied only after its own confirmation.
- "What takes the disk" lists folders by size and opens them in the file
  manager; it never deletes.
- The window removes `~/.cache` and the trash as the person. The two system
  parts go through `big-free-space packages journal`, run by pkexec
  (`br.com.biglinux.free-space.policy`), which takes no other word.

## Checks

```bash
python3 -m pytest -q tests
scripts/update-translations.sh   # after changing a string
shellcheck big-btrfs-snapshot/usr/bin/big-btrfs-snapshot tests/big-btrfs-snapshot-loop-test \
	big-free-space/usr/bin/big-free-space
sudo tests/big-btrfs-snapshot-loop-test   # as root, on a test machine: a btrfs in a file
```

`systemd-exposure.json` pins the highest `systemd-analyze security` exposure
each system service may reach; raise one only after reviewing why.
