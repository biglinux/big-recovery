"""big-btrfs-snapshot as the window runs it, and Pamac's part of the settings."""

import json
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from big_recovery_kit import commands

CLI = "/usr/bin/big-btrfs-snapshot"
# What each message of the tool starts with.
NAME = "big-btrfs-snapshot: "
# The tool for another installed system's disk, under a polkit action that asks
# for the password every time.
OTHER_SYSTEM = "/usr/lib/big-btrfs-snapshot/other-system"


def _own_words(result: commands.Result) -> commands.Result:
    """The tool speaks the person's language and the programs it runs may not:
    theirs goes to the journal when the tool said what happened."""
    lines = result.err.splitlines()
    own = [line.removeprefix(NAME) for line in lines if line.startswith(NAME)]
    if not own:
        return result
    if len(own) < len(lines):
        print(result.err, file=sys.stderr)
    return replace(result, err="\n".join(own))


def run(
    args: list[str],
    done: Callable[[commands.Result], None],
    as_root: bool = True,
    other_system: bool = False,
) -> None:
    """Runs big-btrfs-snapshot, as root unless told otherwise, and hands done
    its result; with other_system, for another system's disk."""
    if other_system:
        command = ["pkexec", OTHER_SYSTEM, *args]
    elif as_root:
        command = ["pkexec", CLI, *args]
    else:
        command = [CLI, *args]
    commands.run(command, lambda result: done(_own_words(result)))


def run_steps(
    args: list[str],
    step: Callable[[dict], None],
    done: Callable[[commands.Result], None],
) -> None:
    """Runs big-btrfs-snapshot as root with --json and hands step each object
    it prints as it comes, then done its result."""

    def read(line: str) -> None:
        try:
            parsed = json.loads(line)
        except ValueError:
            return  # a line meant for a person
        if isinstance(parsed, dict):
            step(parsed)

    commands.run_lines(
        ["pkexec", CLI, *args, "--json"],
        read,
        lambda result: done(_own_words(result)),
    )


def started_live() -> bool:
    """Whether this is the live system: the ISO's boot loader names its
    image on the kernel command line."""
    return "misobasedir=" in Path("/proc/cmdline").read_text()


def read_pamac(done: Callable[[dict | None], None]) -> None:
    """Pamac's restore point before each update, as its configuration says;
    None where Pamac is missing or has no such setting."""

    def answered(result: commands.Result) -> None:
        try:
            config = json.loads(result.out)["configuration"]
            pamac = {
                "enabled": config["SnapshotEnabled"] == "true",
                "keep": int(config["SnapshotMaxCount"]),
                "days": int(config["SnapshotMaxAgeDays"]),
            }
        except ValueError, KeyError, TypeError:
            pamac = None
        done(pamac)

    commands.run(["pamac", "config", "--json"], answered)
