# How it works

Three programs share one package because they need each other: System Recovery opens the
other two, and all three use the same way of running commands as root.

| Program | Window | What changes the system |
|---|---|---|
| System Recovery | `big-recovery` | `/usr/lib/big-recovery/root-helper` |
| Restore Points | `big-btrfs-snapshot-gtk` | `/usr/bin/big-btrfs-snapshot` |
| Free Up Space | `big-free-space-gtk` | `/usr/bin/big-free-space` |

The windows are GTK 4 and libadwaita, in Python, and run as the person. They draw and
ask; what needs root is in the shell commands of the last column.

## Root

Each command runs through pkexec, with a polkit action of its own:

| Action | Command | Password |
|---|---|---|
| `br.com.biglinux.recovery.root-helper` | `root-helper` | Every time |
| `br.com.biglinux.btrfs-snapshot` | `big-btrfs-snapshot` | Kept for a few minutes |
| `br.com.biglinux.btrfs-snapshot.other-system` | `/usr/lib/big-btrfs-snapshot/other-system` | Every time |
| `br.com.biglinux.free-space` | `big-free-space` | Every time |

- `root-helper` and `big-free-space` take words from a fixed list, plus the release of an
  installed kernel. They refuse anything else before changing anything.
- `other-system` is the only way through pkexec to the disk of another system, so the
  answer polkit keeps for the usual action never reaches it.
- Both commands that run pacman first source `release-stale-lock`. It removes a pacman
  lock only when nothing holds it, and stops when another program is changing packages.

`tests/test_policies.py` holds the table above, and the tests of each command hold what it
refuses.

## Shared by the windows

`big_recovery_kit`, in System Recovery's directory, is in the module path of the three:

- `commands.py` runs a program without blocking the window and tells pkexec's own answers
  (cancelled, not allowed) from the program's. Ruff refuses `Gio.Subprocess`, whose callback
  can be lost.
- `interface.py` holds the widgets and texts the windows show alike.
- `low_space.py` says when the disk is too full.

## System Recovery

### The session

`/usr/lib/big-recovery/session` is a login session, listed as "System Recovery" on the
login screen; the Repair button of BigLinux's Plasma Login theme opens it. It runs as the
person who logs in, in this order:

1. Find the desktop of the last login (`desktop.py` reads it from the journal), and make
   it the session of the next login again.
2. Start that desktop's compositor (KWin, Mutter or big-compositor) with a clean
   configuration, because the person's own may be what broke the desktop.
3. When the compositor fails within seconds, start it once more drawn in software. When
   that fails too, start labwc, also drawn in software.
4. Inside it, start the password agent, the screen reader for whoever uses one, and
   `big-recovery`. When its window closes, the session ends.

The session always ends with success: Plasma Login shows no login screen after a session
that failed. A pacman hook hides labwc's own session, since labwc is installed only for
step 3.

### The window

| Module | What it owns |
|---|---|
| `checks.py` | What is wrong, read without changing anything. What it cannot read is no finding |
| `home.py` | The first page: findings in the order to fix them, symptoms, tools |
| `window.py` | The page of each repair, and running it |
| `actions.py` | What each repair runs, and the facts its page shows |
| `help.py` | The code for the phone and the report on the computer |
| `panel.py` | The bar at the bottom. A layer-shell surface where the compositor has it (all but Mutter), so maximized windows leave it free |
| `desktop.py` | The last desktop and its own tools: files, terminal, network settings |
| `wifi_agent.py` | Asks for Wi-Fi passwords, which a desktop shell would do |
| `kwin.py` | Brings an opened program to the front, which only KWin allows |

An interrupted update continues in a system service outside the session, with shutdown
blocked, so it finishes even when the session ends.

The screen reader is Orca's user unit, `orca.service`. The session starts it for whoever
has it on at the desktop. The button and `Super+Alt+S` change this session only.

## Restore Points

### The command

`big-btrfs-snapshot` takes, lists, prunes and restores. It is a single Bash file over
`btrfs-progs`, `jq` and what every system has: a restore is needed most after an update that
broke the system, and such an update can break Python too. The same file works from a live
system, with `--device`.

A restore point is a btrfs snapshot in Timeshift's layout:

```text
timeshift-btrfs/snapshots/2026-01-31_12-00-00/
├── @           the system
├── @home       /home, when the option is on
└── info.json   its date, kind and comment
```

Timeshift, Pamac and grub-btrfs read the same layout, so each program sees the restore
points of the others.

### Who takes them

- Where Timeshift has a schedule for this btrfs, Timeshift keeps taking them, and the
  window changes Timeshift's settings.
- Elsewhere `big-btrfs-snapshot.timer` looks every hour at what is due, from
  `/etc/big-btrfs-snapshot.conf`. Without that file: one a day, five kept.
- Pamac takes one before each update, where it has that option. They are Pamac's to
  remove.

Pruning never removes a restore point with a comment. The package turns the timer on
once; a person who turns it off keeps it off.

### A package change in progress

While pacman's lock exists the system may not start, so no restore point is taken; the
timer tries again an hour later. One that Timeshift took at such a moment has the lock
inside. It counts neither as the day's nor toward the number kept, and `restore` warns
about it.

### The boot menu

`grub-btrfs` writes the list of restore points the boot menu shows, which takes seconds.
The command runs it only when a restore point changed: it gives the list the date of the last
change, and any later one makes the two differ.

The generator calls `grub-probe`, which waits for btrfs to write what is due, and right after a
removal that takes many seconds. So `delete` takes the entry out of the list itself, and the next
run of the tool's schedule has the generator write the list again. The generator runs at once
where the list lacks a restore point, is older than a change to one, has a date still to come, or
would be left empty.

### Sizes

`restore-point-sizes` counts what removing each restore point frees. It does not use btrfs
quotas, which stall the system while a restore point is removed. It walks the trees of all
subvolumes on the disk, skips what they share, and reads only the parts that nothing but
restore points reaches.

- Restore points share most of what they hold, so the sizes do not add up to the total.
- A count blocks nothing. When a restore point is removed meanwhile, the count starts over
  with those left.
- During a balance, or with metadata in RAID5 or RAID6, there are no figures.
- The last count is kept in `/var/cache/big-btrfs-snapshot/space.json`. The window shows it
  at once, and counts again when it is of other restore points or a day old.

### The window

| Module | What it owns |
|---|---|
| `tool.py` | Running the command, and Pamac's part of the settings |
| `points.py` | What is said of each restore point, and which ones a cleanup may remove |
| `timeline.py` | The list |
| `removal.py`, `restore.py` | Their dialogs |
| `schedule.py` | The schedule in words, and the page that changes it |
| `explain.py` | The page that explains restore points |
| `live.py` | From a live system: choosing the installed system to restore |

A cleanup never removes the newest restore point that holds a whole system.

## Free Up Space

`space.py` measures everything without a password and removes the person's own part:
`~/.cache` and, after its own confirmation, the trash of every drive. The rest goes through
`big-free-space`: `packages` removes cached packages other than the installed versions, and
`journal` the system records older than 7 days.

"What takes the disk" lists folders by size and opens them in the file manager. It never
deletes.
