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
  configuration with big-recovery alone; closing big-recovery ends it.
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

## Checks

```bash
python3 -m pytest -q tests
scripts/update-translations.sh   # after changing a string
```
