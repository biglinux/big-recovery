"""How a program's end reaches the window: its callback always comes, and what
it printed survives bytes that are not UTF-8."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gi.repository import GLib

from big_recovery_kit import commands


class TestCommands(unittest.TestCase):
    def setUp(self):
        stubs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (stubs / "pkexec").symlink_to("/bin/sh")
        path = f"{stubs}:{os.environ['PATH']}"
        self.enterContext(mock.patch.dict(os.environ, PATH=path))

    def run_shell(
        self, script: str, merge_errors: bool = False, through_pkexec: bool = False
    ) -> tuple[list[str], commands.Result]:
        loop = GLib.MainLoop()
        lines, results = [], []

        def done(result: commands.Result) -> None:
            results.append(result)
            loop.quit()

        shell = "pkexec" if through_pkexec else "sh"
        commands.run_lines([shell, "-c", script], lines.append, done, merge_errors)
        GLib.timeout_add_seconds(10, loop.quit)
        loop.run()
        self.assertEqual(len(results), 1)
        return lines, results[0]

    def test_output_and_errors_apart(self):
        lines, result = self.run_shell("echo one; echo wrong >&2; echo two; exit 3")
        self.assertEqual(lines, ["one", "two"])
        self.assertEqual((result.status, result.err), (3, "wrong"))
        self.assertTrue(result.ran)

    def test_errors_among_lines(self):
        lines, result = self.run_shell("echo one; echo wrong >&2; echo two", True)
        self.assertEqual(lines, ["one", "wrong", "two"])
        self.assertTrue(result.ok)

    def test_other_encoding_kept(self):
        lines, result = self.run_shell(r"printf 'tom\351\nend\n'; printf '\377' >&2")
        self.assertEqual(lines, ["tom\N{REPLACEMENT CHARACTER}", "end"])
        self.assertEqual(result.err, "\N{REPLACEMENT CHARACTER}")

    def test_password_answers(self):
        # pkexec(1): 126 for a dismissed dialog, 127 without authorization.
        for status, cancelled in ((126, True), (127, False)):
            with self.subTest(status=status):
                script = f"echo raw >&2; exit {status}"
                _lines, result = self.run_shell(script, through_pkexec=True)
                self.assertEqual((result.cancelled, result.ran), (cancelled, False))
                self.assertNotIn("raw", result.message)
                # A shell ends with the same two when a command it needs is missing.
                _lines, result = self.run_shell(script)
                self.assertEqual((result.cancelled, result.ran), (False, True))
                self.assertEqual(result.message, "raw")

    def test_missing_program_reported(self):
        loop = GLib.MainLoop()
        results = []

        def done(result: commands.Result) -> None:
            results.append(result)
            loop.quit()

        commands.run(["/nonexistent/program"], done)
        GLib.timeout_add_seconds(10, loop.quit)
        loop.run()
        self.assertEqual(results[0].status, -1)
        self.assertIn("/nonexistent/program", results[0].message)
