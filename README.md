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
working, also on the live system (`--device`). Its settings,
`/etc/big-btrfs-snapshot.conf`, are taken over from Timeshift's the first
time; `big-btrfs-snapshot.timer` runs the schedule. Pamac's own snapshots
(those with a `pamac.json`) and snapshots with a comment are never pruned:
Pamac keeps its own, and `set update=yes|no update-keep=N` changes that
through `pamac config` where Pamac has the `SnapshotEnabled` setting.

## Checks

```bash
python3 -m pytest -q tests
scripts/update-translations.sh   # after changing a string
shellcheck big-btrfs-snapshot/usr/bin/big-btrfs-snapshot tests/big-btrfs-snapshot-loop-test
sudo tests/big-btrfs-snapshot-loop-test   # as root, on a test machine: a btrfs in a file
```

`systemd-exposure.json` pins the highest `systemd-analyze security` exposure
each system service may reach; raise one only after reviewing why.
