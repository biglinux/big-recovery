"""What the window says of each restore point (its moment, its kind, the space
it frees) and which ones a cleanup may remove."""

import datetime
import gettext
from typing import NamedTuple

from gi.repository import GLib

_ = gettext.gettext
ngettext = gettext.ngettext

# Timeshift's words for the replaced system a restore keeps.
BEFORE_RESTORING = "Before restoring '"
# Below this, removing a restore point is said to free little: the rest of
# what it holds is kept by other points too.
LITTLE = 100 * 1000 * 1000


class SpaceCount(NamedTuple):
    """What removing restore points frees, by name."""

    frees: dict[str, int]
    # What each one frees with all older ones, and what all of them free.
    # Shared space is counted for the whole set, so a count of other restore
    # points has neither.
    with_older: dict[str, int]
    together: int | None


NOT_COUNTED = SpaceCount({}, {}, None)


def space_count(count: dict, points: list[dict]) -> SpaceCount:
    """The tool's count, as far as it holds for these restore points."""
    frees = {point["name"]: point["frees"] for point in count["points"]}
    if list(frees) != [point["name"] for point in points]:
        return SpaceCount(frees, {}, None)
    with_older = {point["name"]: point["with_older"] for point in count["points"]}
    return SpaceCount(frees, with_older, count["together"])


def local(created: int, zone: GLib.TimeZone) -> GLib.DateTime:
    return GLib.DateTime.new_from_unix_utc(created).to_timezone(zone)


def days_ago(moment: GLib.DateTime) -> int:
    today = GLib.DateTime.new_now(moment.get_timezone())
    return (datetime.date(*today.get_ymd()) - datetime.date(*moment.get_ymd())).days


def day_title(moment: GLib.DateTime) -> str:
    match days_ago(moment):
        case 0:
            return _("Today")
        case 1:
            return _("Yesterday")
    # TRANSLATORS: a day heading, strftime format, e.g. "Wednesday, November 25".
    return moment.format(_("%A, %B %-d"))


def when(moment: GLib.DateTime) -> str:
    """The moment as a person says it: today or yesterday with the time, else the date."""
    match days_ago(moment):
        case 0:
            # TRANSLATORS: %s is a time of day.
            return _("today, %s") % moment.format("%H:%M")
        case 1:
            # TRANSLATORS: %s is a time of day.
            return _("yesterday, %s") % moment.format("%H:%M")
    return date_time(moment)


def date_time(moment: GLib.DateTime) -> str:
    """The date and time alone, for sentences: a translation can then put the
    preposition its language needs before a date."""
    # TRANSLATORS: strftime format for a date and time, e.g. "November 25, 22:05".
    return moment.format(_("%B %-d, %H:%M"))


def date(moment: GLib.DateTime) -> str:
    # TRANSLATORS: strftime format for a date alone, e.g. "November 25".
    return moment.format(_("%B %-d"))


def newest_whole(order: list[dict]) -> int:
    """Where the newest restore point is that holds a whole system. When none
    does, one that may not start still goes before one without a system."""
    whole = [k for k, point in enumerate(order) if not point["unfinished"]]
    if not whole:
        whole = [k for k, point in enumerate(order) if point["system"]]
    return whole[-1] if whole else len(order) - 1


def cleanup_choices(order: list[dict], with_older: dict[str, int]) -> list[int]:
    """How many of the oldest restore points each cleanup choice removes: all
    before the newest whole one, all but one of those, and up to two smaller
    removals, each freeing at least 1 GB and 10% more than the one before it.
    While the space is not counted, half of them. Nothing past a point in use."""
    most = newest_whole(order)
    reachable: list[int] = []
    for point in order[:most]:
        if point["in_use"]:
            break
        reachable.append(with_older.get(point["name"], 0))
    choices: list[int] = []
    freed = 0
    for removed, frees in enumerate(reachable[: most - 2], start=1):
        if frees - freed >= 1000**3 and frees >= freed * 1.1:
            choices.append(removed)
            freed = frees
    choices = choices[-2:]
    if not with_older and most > 2:
        choices.append(most // 2)
    choices += (most - 1, most)
    return [removed for removed in choices if 0 < removed <= len(reachable)]


def kind(point: dict) -> tuple[str, str]:
    """The kind a restore point is drawn as, and its name."""
    tags = point["tags"]
    if point["pamac"]:
        return "update", _("Before updating")
    if point["comment"].startswith(BEFORE_RESTORING):
        return "before", _("Before restoring")
    if "boot" in tags:
        return "boot", _("At startup")
    for tag, name in (
        ("hourly", _("Hourly")),
        ("daily", _("Daily")),
        ("weekly", _("Weekly")),
        ("monthly", _("Monthly")),
    ):
        if tag in tags:
            return "scheduled", name
    return "manual", _("Created by you")


def detail(point: dict, kind_id: str, zone: GLib.TimeZone) -> str:
    """The line under the time, only when it says something the kind does not."""
    if kind_id == "update":
        counts = point["counts"] or {}
        parts = []
        if upgraded := counts.get("upgraded"):
            parts.append(ngettext("%d upgraded", "%d upgraded", upgraded) % upgraded)
        if installed := counts.get("installed"):
            parts.append(
                ngettext("%d installed", "%d installed", installed) % installed
            )
        if removed := counts.get("removed"):
            parts.append(ngettext("%d removed", "%d removed", removed) % removed)
        return " · ".join(parts)
    if kind_id == "before":
        restored = point["comment"].removeprefix(BEFORE_RESTORING).rstrip("'")
        moment = GLib.DateTime.new_from_iso8601(restored.replace(" ", "T"), zone)
        # TRANSLATORS: %s is a date and time, e.g. "November 25, 22:05".
        return _("Undoes going back to %s") % (
            date_time(moment) if moment else restored
        )
    # A point made by hand that the schedule also tagged keeps its name.
    return f"“{point['comment']}”" if point["comment"] else ""
