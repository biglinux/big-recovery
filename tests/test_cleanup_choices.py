"""Which cleanup choices Free up space offers, from the space each prefix of
the oldest restore points frees; the expected choices follow the rule in the
window's design: keep one, keep two, and up to two larger steps."""

import sys
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

TREE = (
    Path(__file__).resolve().parent.parent
    / "big-btrfs-snapshot/usr/share/big-btrfs-snapshot"
)
sys.path.insert(0, str(TREE))

from big_btrfs_snapshot.window import cleanup_choices

GB = 1000**3


def points(
    count: int,
    in_use: int | None = None,
    unfinished: tuple[int, ...] = (),
    empty: tuple[int, ...] = (),
) -> list[dict]:
    return [
        {
            "name": str(k),
            "in_use": k == in_use,
            "unfinished": k in unfinished or k in empty,
            "system": k not in empty,
        }
        for k in range(count)
    ]


class CleanupChoices(unittest.TestCase):
    def test_choices(self) -> None:
        # Freed by removing the k oldest, for k = 1, 2, ...: a disk where large
        # files deleted later are held from the 8th point on.
        held_late = [2.51, 2.83, 2.91, 3.85, 4.07, 4.83, 18.18, 107.92, 108.01, 108.02]
        cases = [
            # (points, in use, freed by prefix in GB, expected removed counts)
            (11, None, held_late, [7, 8, 9, 10]),
            (3, None, [1.5, 2.0], [1, 2]),
            (2, None, [1.5], [1]),
            (1, None, [], []),
            # Nothing past a point in use is offered.
            (11, 5, held_late, [1, 4]),
            # Keeping one or two is offered however little it frees.
            (4, None, [0.01, 0.02, 0.05], [2, 3]),
            # Nothing past a point whose space was not counted.
            (4, None, [1.5], [1]),
            # Before any space is counted: half of them, keep two, keep one.
            (11, None, [], [5, 9, 10]),
            (4, None, [], [1, 2, 3]),
            (3, None, [], [1, 2]),
            (2, None, [], [1]),
            (11, 7, [], [5]),
            (11, 0, [], []),
        ]
        for count, in_use, freed, expected in cases:
            order = points(count, in_use)
            with_older = {
                point["name"]: int(gb * GB)
                for point, gb in zip(order, freed, strict=False)
            }
            with self.subTest(count=count, in_use=in_use, freed=freed):
                self.assertEqual(cleanup_choices(order, with_older), expected)

    def test_newest_whole_point_stays(self) -> None:
        # Too little for any choice but the ones always offered.
        with_older = {str(k): k + 1 for k in range(3)}
        cases = [
            # (unfinished points, points without a system, expected removed counts)
            ((3,), (), [1, 2]),
            ((2, 3), (), [1]),
            ((1, 2, 3), (), []),
            # With none whole, the newest that holds a system stays.
            ((0, 1, 2, 3), (), [2, 3]),
            ((0, 1, 2), (3,), [1, 2]),
            ((0,), (1, 2, 3), []),
        ]
        for unfinished, empty, expected in cases:
            with self.subTest(unfinished=unfinished, empty=empty):
                order = points(4, unfinished=unfinished, empty=empty)
                self.assertEqual(cleanup_choices(order, with_older), expected)


if __name__ == "__main__":
    unittest.main()
