"""
Tests for v2.1.1 bug fixes: agent rebuild preserving conversation state,
search_files exclusion of vendor/binary files, git_commit protected-path
handling, skill-name sanitization, and prompt markup stripping.

Run:  python -m unittest discover -s tests
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ioscode.agent import Mode
from ioscode.tools import GitCommitTool, SearchFilesTool
from ioscode.skills import SkillManager


def _git(wd, *args, check=False):
    subprocess.run(["git", *args], cwd=wd, check=check, capture_output=True,
                   text=True)


class AgentRebuildPreservesStateTest(unittest.TestCase):
    """/plan, /build, /model, /provider, /connect must not wipe the chat."""

    def test_rebuild_keeps_mode_history_and_usage(self):
        with tempfile.TemporaryDirectory() as wd, tempfile.TemporaryDirectory() as home:
            os.environ["HOME"] = home
            try:
                from ioscode.cli import Session
                sess = Session(workdir=wd)
                sess.agent.set_mode(Mode.PLAN)
                sess.agent.history.append({"role": "user", "content": "keep me"})
                sess.agent.total_usage["input"] = 42
                sess._build_agent()
                self.assertIs(sess.agent.mode, Mode.PLAN)
                self.assertEqual(sess.agent.history, [{"role": "user", "content": "keep me"}])
                self.assertEqual(sess.agent.total_usage["input"], 42)
            finally:
                os.environ.pop("HOME", None)


class SearchFilesExclusionsTest(unittest.TestCase):
    def test_skips_vendor_dirs_and_binaries(self):
        with tempfile.TemporaryDirectory() as wd:
            Path(wd, ".venv", "lib").mkdir(parents=True)
            Path(wd, ".venv", "lib", "x.py").write_text("SECRET = 1\n")
            Path(wd, "real.py").write_text("SECRET = 2\n")
            Path(wd, "data.zip").write_bytes(b"SECRET\x00\x01")
            out = SearchFilesTool().execute("SECRET", workdir=wd)
            self.assertIn("real.py", out)
            self.assertNotIn("lib/x.py", out)
            self.assertNotIn("data.zip", out)

    def test_invalid_regex_returns_friendly_error(self):
        with tempfile.TemporaryDirectory() as wd:
            out = SearchFilesTool().execute("(", workdir=wd)
            self.assertIn("invalid regex", out)


class GitCommitProtectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wd = tempfile.mkdtemp()
        _git(cls.wd, "init", "-q")
        _git(cls.wd, "config", "user.email", "t@t")
        _git(cls.wd, "config", "user.name", "t")
        Path(cls.wd, "a.txt").write_text("hello\n")
        Path(cls.wd, ".env").write_text("SECRET=1\n")
        _git(cls.wd, "add", "a.txt")
        _git(cls.wd, "commit", "-qm", "init")

    def test_all_protected_paths_aborts_without_staging(self):
        res = GitCommitTool().execute("fix", paths=[".env"], workdir=self.wd)
        self.assertIn("protected", res)
        # nothing should have been staged as a side effect
        out = subprocess.run(["git", "status", "--short"], cwd=self.wd,
                             capture_output=True, text=True).stdout
        self.assertNotIn("M ", out)

    def test_clean_tree_reports_nothing_to_stage(self):
        _git(self.wd, "stash", "-q")
        try:
            res = GitCommitTool().execute("fix", workdir=self.wd)
            self.assertIn("nothing to stage", res)
        finally:
            _git(self.wd, "stash", "pop", "-q")


class SkillLoadSanitizationTest(unittest.TestCase):
    def test_load_sanitizes_name_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as wd:
            mgr = SkillManager(skills_dir=Path(wd, "skills"))
            mgr.create_skill("ok", "d", "i")
            self.assertIsNotNone(mgr.load("ok"))
            self.assertIsNone(mgr.load("../.."))
            self.assertIsNone(mgr.load("../../x"))
            self.assertIsNone(mgr.load("..%2f.."))


class SessionNumericSelectionTest(unittest.TestCase):
    """Sessions can be resumed/deleted by the # shown in /session list."""

    def test_resolve_by_number_id_and_bounds(self):
        with tempfile.TemporaryDirectory() as wd, tempfile.TemporaryDirectory() as home:
            os.environ["HOME"] = home
            try:
                from ioscode.cli import Session
                from ioscode.session import SessionManager
                sess = Session(workdir=wd)
                mgr = SessionManager(sessions_dir=Path(home, ".ioscode", "sessions"))
                sess.sessions = mgr
                mgr.create(wd, history=[{"role": "user", "content": "first"}])
                mgr.create(wd, history=[{"role": "user", "content": "second"}])
                recs = mgr.list()
                self.assertEqual(sess._resolve_session("1")["id"], recs[0]["id"])
                self.assertEqual(sess._resolve_session(str(len(recs)))["id"], recs[-1]["id"])
                self.assertIsNone(sess._resolve_session("999"))
                # pasting a full id still works
                self.assertEqual(sess._resolve_session(recs[1]["id"])["id"], recs[1]["id"])
            finally:
                os.environ.pop("HOME", None)


class PromptMarkupStripTest(unittest.TestCase):
    def test_colorless_prompt_strips_markup(self):
        from rich.console import Console

        from ioscode.ui import _styled_prompt
        console = Console(no_color=True)
        self.assertEqual(_styled_prompt("[bold green]you[/bold green] ", console), "you ")
        self.assertEqual(_styled_prompt("[red]x[/red]", console), "x")


if __name__ == "__main__":
    unittest.main()
