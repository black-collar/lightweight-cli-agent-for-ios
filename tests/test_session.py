"""
Tests for v2.1.0: conversation session persistence (/session) and
skill installation from the SKILL.md ecosystem (opencode / Claude /
OpenAI-compatible).

Run:  python -m unittest discover -s tests
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ioscode.session import SessionManager
from ioscode.skills import SkillManager


class ReadLineEOFTest(unittest.TestCase):
    """EOF on a non-tty stdin must exit the REPL, not spin forever."""

    def test_non_tty_eof_raises_eoferror(self):
        from rich.console import Console

        from ioscode.ui import read_line

        with mock.patch.object(sys.stdin, "isatty", return_value=False), \
                mock.patch("builtins.input", side_effect=EOFError), \
                mock.patch.object(Console, "print"):
            with self.assertRaises(EOFError):
                read_line("> ", Console())

    def test_non_tty_reads_lines(self):
        from rich.console import Console

        from ioscode.ui import read_line

        with mock.patch.object(sys.stdin, "isatty", return_value=False), \
                mock.patch("builtins.input", side_effect=["hello", "world"]), \
                mock.patch.object(Console, "print"):
            self.assertEqual(read_line("> ", Console()), "hello")
            self.assertEqual(read_line("> ", Console()), "world")


class SessionManagerTest(unittest.TestCase):
    def test_roundtrip_list_resume_delete(self):
        with tempfile.TemporaryDirectory() as wd:
            mgr = SessionManager(sessions_dir=Path(wd, "sessions"))
            rec = mgr.create(wd, history=[{"role": "user", "content": "fix the login bug"}])
            self.assertTrue(rec["id"])

            mgr.update(rec["id"], [
                {"role": "user", "content": "fix the login bug"},
                {"role": "assistant", "content": "done"},
            ], wd)

            loaded = mgr.load(rec["id"])
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["title"], "fix the login bug")
            self.assertEqual(loaded["turns"], 1)
            self.assertEqual(len(loaded["history"]), 2)

            self.assertEqual(len(mgr.list()), 1)
            self.assertEqual(mgr.list()[0]["id"], rec["id"])

            self.assertTrue(mgr.delete(rec["id"]))
            self.assertIsNone(mgr.load(rec["id"]))
            self.assertEqual(mgr.count(), 0)

    def test_load_missing_returns_none(self):
        with tempfile.TemporaryDirectory() as wd:
            mgr = SessionManager(sessions_dir=Path(wd, "sessions"))
            self.assertIsNone(mgr.load("nope"))
            self.assertFalse(mgr.delete("nope"))

    def test_history_capped(self):
        with tempfile.TemporaryDirectory() as wd:
            mgr = SessionManager(sessions_dir=Path(wd, "sessions"))
            rec = mgr.create(wd, history=[])
            history = [{"role": "user", "content": f"msg {i}"} for i in range(200)]
            mgr.update(rec["id"], history, wd)
            loaded = mgr.load(rec["id"])
            self.assertEqual(len(loaded["history"]), 80)  # SESSION_MAX_MESSAGES
            self.assertEqual(loaded["history"][-1]["content"], "msg 199")
            self.assertEqual(loaded["turns"], 200)


class SkillInstallTest(unittest.TestCase):
    def test_install_from_directory(self):
        """An opencode-style skill dir (~/.agents/skills/<name>) installs and loads."""
        with tempfile.TemporaryDirectory() as wd:
            src = Path(wd, "caveman")
            src.mkdir()
            (src / "SKILL.md").write_text(
                "---\nname: caveman\ndescription: talk like a caveman, save tokens\n"
                "---\n\n# Caveman mode\nGrunt. Short words. Facts only.\n")

            mgr = SkillManager(skills_dir=Path(wd, "skills"))
            out = mgr.install(str(src))
            self.assertIn("caveman", out)
            self.assertIn("Installed", out)

            skill = mgr.load("caveman")
            self.assertIsNotNone(skill)
            self.assertIn("Caveman mode", skill.instructions)
            self.assertIn("caveman", skill.description)
            self.assertIn("caveman", mgr.list_names())

    def test_install_plain_markdown_file(self):
        with tempfile.TemporaryDirectory() as wd:
            src = Path(wd, "my-skill.md")
            src.write_text("# Do the thing\nSteps here.\n")
            mgr = SkillManager(skills_dir=Path(wd, "skills"))
            out = mgr.install(str(src))
            self.assertIn("Installed", out)
            self.assertIn("my-skill", mgr.list_names())
            skill = mgr.load("my-skill")
            self.assertIn("Do the thing", skill.instructions)

    def test_install_url(self):
        body = ("---\nname: reviewer\ndescription: review diffs\n---\n\n"
                "Check the diff, find bugs.\n")
        fake_resp = mock.MagicMock()
        fake_resp.status = 200
        fake_resp.read.return_value = body.encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp) as m:
            with tempfile.TemporaryDirectory() as wd:
                mgr = SkillManager(skills_dir=Path(wd, "skills"))
                out = mgr.install_url(
                    "https://raw.githubusercontent.com/org/repo/main/skills/reviewer/SKILL.md")
                self.assertIsNotNone(mgr.load("reviewer"))
        m.assert_called_once()
        self.assertIn("reviewer", out)

    def test_install_url_error(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=Exception("connection refused")):
            with tempfile.TemporaryDirectory() as wd:
                mgr = SkillManager(skills_dir=Path(wd, "skills"))
                out = mgr.install_url("https://example.invalid/SKILL.md")
        self.assertIn("Error", out)

    def test_reinstall_overwrites(self):
        with tempfile.TemporaryDirectory() as wd:
            src = Path(wd, "s1.md")
            src.write_text("v1\n")
            mgr = SkillManager(skills_dir=Path(wd, "skills"))
            first = mgr.install_local(src)
            second = mgr.install_local(src)
            self.assertIn("Installed", first)
            self.assertIn("Updated", second)


if __name__ == "__main__":
    unittest.main()
