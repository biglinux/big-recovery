# Contributing

Issues and pull requests are welcome. Discuss a change of behavior in an issue first.
Report a security problem privately, with **Report a vulnerability** in the repository's
[Security tab](https://github.com/biglinux/big-recovery/security), never in a public issue.

## Where things are

| Directory | What it holds |
|---|---|
| `big-recovery/` | System Recovery, its login session, and `big_recovery_kit`, which the three windows share |
| `big-btrfs-snapshot/` | Restore Points: the command, its timer and the window |
| `big-free-space/` | Free Up Space: the command and the window |
| `locale/` | The translations of each program |
| `pkgbuild/` | The recipe of the package |
| `scripts/`, `tests/` | The checks, the tests and the installation into a directory |

Each program's directory mirrors the installed tree: `usr/bin` becomes `/usr/bin`.
[docs/architecture.md](docs/architecture.md) says what each module owns and why.

Keep these when you change something:

- A window never changes the system by itself. It runs one of the commands that do, as root
  through pkexec, and each command refuses a request it does not know. A change to that
  boundary (the commands, the polkit actions) needs a test of what it refuses.
- `big-btrfs-snapshot` stays a single Bash file that needs only `btrfs-progs`, `jq` and
  what every system has, because it repairs systems whose Python an update broke.
- The files on the disk stay as Timeshift writes them. Timeshift, Pamac and grub-btrfs read
  them.
- Do not turn on btrfs quotas. They stall the system while a restore point is removed.

## Run it from the source code

Install the package for what it depends on, then start a window from a copy of the source
tree:

```sh
sudo pacman -S --needed big-recovery gettext
git clone https://github.com/biglinux/big-recovery.git
cd big-recovery
tree=$(mktemp -d)
scripts/install-tree "$tree"
share=$tree/usr/share
PYTHONPATH="$share/big-recovery" python3 -P -m big_recovery
PYTHONPATH="$share/big-btrfs-snapshot:$share/big-recovery" python3 -P -m big_btrfs_snapshot
PYTHONPATH="$share/big-free-space:$share/big-recovery" python3 -P -m big_free_space
```

What runs as root is always the installed command, and the windows show the installed
translations. To test a change to either, or to the login session, build the package and
install it in a virtual machine.

## Test

```sh
sudo pacman -S --needed actionlint adwaita-icon-theme appstream breeze-icons bubblewrap \
    desktop-file-utils gettext jq python-pytest ruff shellcheck shfmt typos
scripts/check
```

GitHub runs the same on each pull request. It changes nothing on the computer.

A change to `big-btrfs-snapshot` also needs its own test, which takes, removes and restores
restore points on a btrfs disk in a file. Run it in a virtual machine whose system is on
btrfs:

```sh
sudo tests/big-btrfs-snapshot-loop-test
```

`systemd-exposure.json` holds the highest exposure `systemd-analyze security` may give each
service. Raise one only with the reason in the commit.

## Build the package

The recipe builds a branch, not the files being edited, so commit first:

```sh
cd pkgbuild
BIGLINUX_GIT_URL="file://$(git rev-parse --show-toplevel)" \
    BIGLINUX_GIT_BRANCH="$(git branch --show-current)" makepkg --syncdeps
```

## Texts and translations

Write the text in English inside `_()`, then refresh the catalogs:

```sh
scripts/update-translations.sh
```

It rewrites the template of each program and adds the new texts, untranslated, to every
`locale/PROGRAM/*.po`. Edit only the `.po` files. A new language needs a catalog in each of
the three programs:

```sh
for program in big-recovery big-btrfs-snapshot big-free-space; do
    msginit --locale=ca --input="locale/$program/$program.pot" \
        --output-file="locale/$program/ca.po"
    echo ca >>"locale/$program/LINGUAS"
done
```

Use the same word for the same thing in every text:

| Word | Meaning |
|---|---|
| restore point | A saved moment of the system. The code calls it a snapshot, as btrfs does |
| restore | Bring the system back to a restore point |
| cleanup | Removing what programs create again |
| live system | BigLinux started from the USB drive, not installed |

## Send a change

Open the pull request against `main`, with one subject in each commit. The first line of the
message says what the change does, in the imperative and in up to 72 characters; the body
says why, when that is not obvious.
