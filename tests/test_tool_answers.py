"""How the restore points window reads what big-btrfs-snapshot answers."""

import contextlib
import io
import unittest

from big_btrfs_snapshot import tool
from big_btrfs_snapshot.points import space_count
from big_recovery_kit.commands import Result


class ToolAnswers(unittest.TestCase):
    def test_space_of_same_points(self) -> None:
        count = {
            "together": 9,
            "points": [
                {"name": "a", "frees": 1, "with_older": 1},
                {"name": "b", "frees": 2, "with_older": 6},
            ],
        }
        a, b, c = ({"name": name} for name in "abc")
        for points, with_older, together in (
            ([a, b], {"a": 1, "b": 6}, 9),
            # Removed or taken since the count: what the others share changed.
            ([b], {}, None),
            ([a, b, c], {}, None),
        ):
            with self.subTest(points=points):
                space = space_count(count, points)
                self.assertEqual(space.frees, {"a": 1, "b": 2})
                self.assertEqual(space.with_older, with_older)
                self.assertEqual(space.together, together)

    def test_own_words_shown(self) -> None:
        own = "big-btrfs-snapshot: "
        for printed, shown in (
            (f"{own}Falhou.", "Falhou."),
            (
                f"ERROR: busy\n{own}Falhou.\n{own}Tente depois.",
                "Falhou.\nTente depois.",
            ),
            ("ERROR: busy", "ERROR: busy"),
            ("", ""),
        ):
            with self.subTest(printed=printed):
                with contextlib.redirect_stderr(io.StringIO()) as journal:
                    words = tool._own_words(Result(1, "", printed, True))
                self.assertEqual(words.err, shown)
                self.assertEqual("ERROR" in journal.getvalue(), "\n" in printed)
