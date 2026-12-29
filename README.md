# System Recovery (big-recovery)

Fixes a computer whose desktop does not start, and takes it back to a day when it worked.

![System Recovery showing an update that stopped halfway, with the button that continues it, and the ways to say what else is wrong](docs/screenshots/recovery.png)

The package has three programs:

| Program | What it does | Where it opens |
|---|---|---|
| System Recovery | Finds what is wrong and fixes it: a full disk, no internet, an interrupted update, a video driver that did not start | The login screen |
| Restore Points (Snapshots) | Saves the system every day and brings a saved one back. It needs the system on a btrfs disk | BigLinux's Control Center |
| Free Up Space | Removes what programs create again and shows what takes the disk | BigLinux's Control Center |

They are made for [BigLinux](https://www.biglinux.com.br/), with KDE Plasma, GNOME or
BigDesktop, and speak 30 languages. Where there is no Control Center, the last two are in the
applications menu.

## Install

BigLinux has it in its repositories:

```sh
sudo pacman -S big-recovery
```

## Use

### When the desktop does not start

On the login screen, press **Repair** in BigLinux's theme. On the other login screens,
choose the session **System Recovery** and log in as usual.

The first page checks the computer and lists what it found, in the order to fix it. When
nothing it found explains the problem, choose what is happening: a problem on the screen
or on the desktop. **Go back to an earlier day** opens the restore points, and **Ask for
help** shows a code to open on your phone.

`Super+Alt+S` turns the screen reader on.

### Go back to a restore point

![Restore Points listing the saved moments, each with its size and the button that restores it](docs/screenshots/restore-points.png)

Restore Points saves the system once a day and keeps the last five, unless Timeshift
already does it. **Configure** changes that, and **Create now** saves one before a change
you are not sure about.

**Restore** brings the programs and the settings of the system back at the next start.
Your documents stay as they are; a restore point that has them asks whether to bring them
back too. The system as it was is kept as a restore point, so a restore can be undone.

If the computer does not start at all, start it from the BigLinux USB drive and open
Restore Points there: it finds the installed systems and restores them. The menu shown at
startup lists the restore points too, where `grub-btrfs` is installed.

It reads and writes the restore points of [Timeshift](https://github.com/linuxmint/timeshift)
and Pamac, so the ones you already have appear in the list.

In a terminal, `big-btrfs-snapshot` does the same work:

```sh
sudo big-btrfs-snapshot list
sudo big-btrfs-snapshot create --comment "Before the new driver"
sudo big-btrfs-snapshot restore 2026-01-31_12-00-00
```

`big-btrfs-snapshot --help` lists every command.

### Free up space

![Free Up Space with the free space of the disk and how much the cleanup removes](docs/screenshots/free-up-space.png)

The cleanup removes the installation copies of programs, their temporary files and old
system records. Photos, documents and conversations stay. The trash and the old restore
points are listed apart, for you to decide.

## Help

Report a problem at
[github.com/biglinux/big-recovery/issues](https://github.com/biglinux/big-recovery/issues).
Say which program it was and what it showed.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) says how to run the programs from the source code, test
a change and translate. [docs/architecture.md](docs/architecture.md) explains how they work.

## License

[GPL-3.0-or-later](LICENSE).
