"""
Tests for the v1.6.0 feature set: BM25 codebase index, long-term memory,
git tools, subagent delegation, and parallel tool calls.

Run:  python -m unittest discover -s tests
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ioscode.agent import Agent, AgentConfig, Mode
from ioscode.index import CodeIndex
from ioscode.memory import MemoryStore
from ioscode.providers import LLMResponse, ToolCall
from ioscode.providers import HttpOpenAIProvider, ProviderError, _parse_error_message
from ioscode.tools import (
    GitCommitTool, GitStatusTool, SearchIndexTool, ToolRegistry, default_tools,
)


class ScriptedProvider(HttpOpenAIProvider):
    """Returns pre-queued responses in order - no network needed."""

    def __init__(self, script):
        super().__init__(api_key="test", model="scripted", base_url="http://mock.invalid/v1")
        self.script = list(script)

    def chat(self, messages, system, tools, max_tokens=4096):
        if not self.script:
            return LLMResponse(text="final")
        return self.script.pop(0)


def tool_resp(*tool_calls):
    return LLMResponse(text="", tool_calls=list(tool_calls), stop_reason="tool_use")


def text_resp(text):
    return LLMResponse(text=text, stop_reason="end_turn")


class IndexTest(unittest.TestCase):
    def test_build_and_search(self):
        with tempfile.TemporaryDirectory() as wd:
            Path(wd, "utils.py").write_text(
                "def calc_fibonacci(n):\n    return n\n# fib helper here\n")
            Path(wd, "app.py").write_text(
                "from utils import calc_fibonacci\nprint(calc_fibonacci(10))\n")
            idx = CodeIndex(wd).build()
            self.assertTrue(idx.built)
            hits = idx.search("fib helper")
            self.assertTrue(hits)
            self.assertEqual(hits[0].path, "utils.py")
            self.assertIn("calc_fibonacci", hits[0].snippet)

    def test_excludes_and_search_index_tool(self):
        with tempfile.TemporaryDirectory() as wd:
            Path(wd, "keep.py").write_text("def unique_token_alpha(): pass\n")
            Path(wd, "__pycache__").mkdir()
            Path(wd, "__pycache__", "skip.pyc").write_bytes(b"\x00\x01")
            idx = CodeIndex(wd).build()
            self.assertEqual(idx.file_count(), 1)
            reg = ToolRegistry()
            reg.register_many(default_tools())
            out = reg.execute("search_index", {"query": "unique_token_alpha", "index": idx})
            self.assertIn("keep.py", out)

    def test_search_index_without_index(self):
        reg = ToolRegistry()
        reg.register_many(default_tools())
        out = reg.execute("search_index", {"query": "x"})
        self.assertIn("not available", out)


class MemoryTest(unittest.TestCase):
    def test_roundtrip_search_clear(self):
        with tempfile.TemporaryDirectory() as wd:
            mem = MemoryStore(path=Path(wd, "mem.jsonl"))
            mem.add(wd, "how do I fix the login bug", "change the session timeout")
            mem.add(wd, "add tests for the search feature", "created tests/test_search.py")
            self.assertEqual(mem.count(), 2)
            hits = mem.search("login timeout", workdir=wd)
            self.assertTrue(hits)
            self.assertIn("login bug", hits[0]["query"])
            ctx = mem.context_for("login", workdir=wd)
            self.assertIn("login bug", ctx)
            self.assertIn("<past-sessions>", ctx)
            mem.clear()
            self.assertEqual(mem.count(), 0)

    def test_agent_saves_and_uses_memory(self):
        with tempfile.TemporaryDirectory() as wd:
            mem = MemoryStore(path=Path(wd, "mem.jsonl"))
            agent = Agent(config=AgentConfig(), workdir=wd,
                          provider=ScriptedProvider([text_resp("built the feature")]),
                          memory=mem)
            out = agent.run("build the feature")
            self.assertIn("feature", out)
            self.assertEqual(mem.count(), 1)
            agent2 = Agent(config=AgentConfig(), workdir=wd,
                           provider=ScriptedProvider([text_resp("ok")]), memory=mem)
            agent2.run("what did we build")
            self.assertIn("built the feature", agent2._retrieved_context)


class GitToolsTest(unittest.TestCase):
    def _init_repo(self, wd):
        subprocess.run(["git", "init", "-q"], cwd=wd, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=wd, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=wd, check=True)

    def test_status_diff_commit(self):
        with tempfile.TemporaryDirectory() as wd:
            self._init_repo(wd)
            Path(wd, "a.txt").write_text("one\n")
            reg = ToolRegistry()
            reg.register_many(default_tools())
            status = reg.execute("git_status", {"workdir": wd})
            self.assertIn("a.txt", status)
            self.assertIn("branch:", status)
            committed = reg.execute("git_commit", {"workdir": wd, "message": "add a.txt"})
            self.assertIn("Committed", committed)
            status2 = reg.execute("git_status", {"workdir": wd})
            self.assertNotIn("a.txt", status2)
            Path(wd, "a.txt").write_text("two\n")
            diff = reg.execute("git_diff", {"workdir": wd})
            self.assertIn("-one", diff)
            self.assertIn("+two", diff)

    def test_commit_protects_secrets(self):
        with tempfile.TemporaryDirectory() as wd:
            self._init_repo(wd)
            Path(wd, "ok.py").write_text("x=1\n")
            Path(wd, ".env").write_text("SECRET=1\n")
            reg = ToolRegistry()
            reg.register_many(default_tools())
            committed = reg.execute("git_commit", {"workdir": wd, "message": "commit"})
            self.assertIn("Committed", committed)
            status = reg.execute("git_status", {"workdir": wd})
            self.assertIn(".env", status)  # still untracked
            self.assertNotIn("ok.py", status)


class SubagentTest(unittest.TestCase):
    def test_spawn_subagent(self):
        with tempfile.TemporaryDirectory() as wd:
            Path(wd, "notes.txt").write_text("the secret password is stored in vault.py\n")
            script = [
                tool_resp(ToolCall(id="t1", name="spawn_subagent",
                                   arguments={"task": "find where passwords are stored"})),
                text_resp("subagent report: vault.py holds the passwords"),
                text_resp("done: delegated to subagent"),
            ]
            agent = Agent(config=AgentConfig(), workdir=wd, provider=ScriptedProvider(script))
            agent.on_text = lambda s: None
            out = agent.run("find the password location")
            self.assertIn("done", out)
            self.assertIn("subagent", out)

    def test_subagent_is_read_only_and_depth_limited(self):
        with tempfile.TemporaryDirectory() as wd:
            script = [
                tool_resp(ToolCall(id="t1", name="spawn_subagent",
                                   arguments={"task": "explore"})),
                text_resp("sub done"),
                tool_resp(ToolCall(id="t2", name="spawn_subagent",
                                   arguments={"task": "explore deeper"})),
                text_resp("sub2 done"),
                text_resp("finished"),
            ]
            agent = Agent(config=AgentConfig(), workdir=wd, provider=ScriptedProvider(script))
            agent.on_text = lambda s: None
            agent.run("go")
            self.assertEqual(agent._subagent_depth, 0)


class ParallelToolTest(unittest.TestCase):
    def test_parallel_read_calls(self):
        with tempfile.TemporaryDirectory() as wd:
            Path(wd, "a.txt").write_text("alpha content\n")
            Path(wd, "b.txt").write_text("beta content\n")
            script = [
                tool_resp(ToolCall(id="t1", name="read_file", arguments={"path": "a.txt"}),
                          ToolCall(id="t2", name="read_file", arguments={"path": "b.txt"})),
                text_resp("read both files"),
            ]
            agent = Agent(config=AgentConfig(), workdir=wd, provider=ScriptedProvider(script))
            agent.on_text = lambda s: None
            agent.run("read the files")
            results = [m.get("content", "") for m in agent.history if m.get("role") == "tool"]
            self.assertEqual(len(results), 2)
            self.assertIn("alpha", results[0])
            self.assertIn("beta", results[1])

    def test_write_calls_stay_sequential(self):
        with tempfile.TemporaryDirectory() as wd:
            script = [
                tool_resp(ToolCall(id="t1", name="write_file",
                                   arguments={"path": "x.txt", "content": "x"}),
                          ToolCall(id="t2", name="write_file",
                                   arguments={"path": "y.txt", "content": "y"})),
                text_resp("wrote files"),
            ]
            agent = Agent(config=AgentConfig(auto_approve=True), workdir=wd,
                          provider=ScriptedProvider(script))
            agent.on_text = lambda s: None
            agent.run("write two files")
            self.assertTrue(Path(wd, "x.txt").is_file())
            self.assertTrue(Path(wd, "y.txt").is_file())


class ProviderErrorTest(unittest.TestCase):
    def test_parse_and_classify(self):
        err = ProviderError(
            429, _parse_error_message('{"error": {"message": "session usage limit reached"}}'))
        self.assertEqual(err.provider_message, "session usage limit reached")
        self.assertIn("usage limit", err.hint)
        self.assertIn("wait", err.next_step.lower())

    def test_message_shapes(self):
        self.assertEqual(_parse_error_message("plain text"), "plain text")
        self.assertEqual(_parse_error_message('{"error": "oops"}'), "oops")
        self.assertEqual(_parse_error_message('{"message": "hi"}'), "hi")
        self.assertEqual(_parse_error_message('{"error": {"type": "no"} }'), "no")

    def test_hints_for_common_codes(self):
        self.assertIn("subscription", ProviderError(403).hint)
        self.assertIn("key", ProviderError(401).hint)
        self.assertIn("servers", ProviderError(502).hint)
        self.assertEqual(ProviderError(403).status, 403)


if __name__ == "__main__":
    unittest.main()
