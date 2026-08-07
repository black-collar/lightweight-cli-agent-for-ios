"""
tools.py
========
Built-in tool system + ToolRegistry.

INBUILT ABILITIES:
  read-only (auto-approved): read_file, list_directory, search_files,
    search_index, spawn_subagent, git_status, git_diff
  write/exec (require confirmation or blocked if system_access is off):
    write_file, edit_file, run_command, install_package, add_skill,
    git_commit

All file tools are sandboxed to the configured working directory.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shlex
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional

from .index import BINARY_EXTS, EXCLUDE_DIRS


class Tool(ABC):
    name: str = "base_tool"
    description: str = "Override me."
    write: bool = False

    @abstractmethod
    def schema(self) -> Dict[str, Any]: ...

    @abstractmethod
    def execute(self, **kwargs: Any) -> str: ...

    @staticmethod
    def _safe_path(workdir: str, path: str) -> Path:
        base = Path(workdir).resolve()
        resolved = (base / path).resolve()
        try:
            resolved.relative_to(base)
        except ValueError:
            raise PermissionError(f"Path '{path}' escapes the working directory.")
        return resolved


class ReadFileTool(Tool):
    name = "read_file"
    description = "Read the complete contents of a text file."

    def schema(self):
        return {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path to read."}},
            "required": ["path"]}

    def execute(self, path: str, workdir: str = ".") -> str:
        fp = self._safe_path(workdir, path)
        if not fp.is_file():
            return f"Error: '{path}' is not a file or does not exist."
        try:
            return fp.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return f"Error reading file: {exc}"


class ListDirectoryTool(Tool):
    name = "list_directory"
    description = "List files and directories at a given path."

    def schema(self):
        return {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative directory path (default: '.')."}},
            "required": []}

    def execute(self, path: str = ".", workdir: str = ".") -> str:
        dp = self._safe_path(workdir, path)
        if not dp.is_dir():
            return f"Error: '{path}' is not a directory."
        entries: List[str] = []
        for entry in sorted(dp.iterdir()):
            tag = "DIR " if entry.is_dir() else "FILE"
            entries.append(f"[{tag}] {entry.name}")
        return "\n".join(entries) or "(empty directory)"


class SearchFilesTool(Tool):
    name = "search_files"
    description = "Recursively search for a regex pattern in all text files."

    def schema(self):
        return {"type": "object", "properties": {
            "pattern": {"type": "string", "description": "Regex to search for."},
            "path": {"type": "string", "description": "Directory to search (default: '.')."},
            "glob": {"type": "string", "description": "Filename glob filter, e.g. '*.py' (default: '*')."},
        }, "required": ["pattern"]}

    def execute(self, pattern: str, path: str = ".", glob: str = "*", workdir: str = ".") -> str:
        dp = self._safe_path(workdir, path)
        base = Path(workdir).resolve()
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            return f"Error: invalid regex '{pattern}': {exc}"
        matches: List[str] = []
        for root, dirs, files_ in os.walk(dp):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            for fname in files_:
                if not fnmatch.fnmatch(fname, glob):
                    continue
                fp = Path(root) / fname
                if fp.suffix.lower() in BINARY_EXTS:
                    continue
                try:
                    lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                except Exception:
                    continue
                for i, line in enumerate(lines, 1):
                    if regex.search(line):
                        rel = fp.relative_to(base)
                        matches.append(f"{rel}:{i}: {line.strip()}")
                        if len(matches) >= 100:
                            matches.append("... [truncated at 100 matches]")
                            return "\n".join(matches)
        return "\n".join(matches) if matches else "No matches found."


class WriteFileTool(Tool):
    name = "write_file"
    description = "Create or overwrite a file with the given content. Creates parent directories if needed."
    write = True

    def schema(self):
        return {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path."},
            "content": {"type": "string", "description": "Full file contents."},
        }, "required": ["path", "content"]}

    def execute(self, path: str, content: str, workdir: str = ".") -> str:
        fp = self._safe_path(workdir, path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} chars to '{path}'."


class EditFileTool(Tool):
    name = "edit_file"
    description = "Replace an exact string in a file. Fails if old_text is not found or appears more than once."
    write = True

    def schema(self):
        return {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path."},
            "old_text": {"type": "string", "description": "Exact text to replace."},
            "new_text": {"type": "string", "description": "Replacement text."},
        }, "required": ["path", "old_text", "new_text"]}

    def execute(self, path: str, old_text: str, new_text: str, workdir: str = ".") -> str:
        fp = self._safe_path(workdir, path)
        if not fp.is_file():
            return f"Error: '{path}' does not exist."
        text = fp.read_text(encoding="utf-8")
        count = text.count(old_text)
        if count == 0:
            return "Error: old_text not found in file."
        if count > 1:
            return f"Error: old_text found {count} times - provide more context."
        fp.write_text(text.replace(old_text, new_text), encoding="utf-8")
        return f"Edited '{path}' (1 replacement)."


class RunCommandTool(Tool):
    name = "run_command"
    description = "Execute a shell command in the working directory and return stdout + stderr."
    write = True

    def schema(self):
        return {"type": "object", "properties": {
            "command": {"type": "string", "description": "Shell command to run."},
            "timeout": {"type": "integer", "description": "Timeout in seconds (default 120)."},
        }, "required": ["command"]}

    def execute(self, command: str, timeout: int = 120, workdir: str = ".") -> str:
        try:
            result = subprocess.run(command, shell=True, cwd=workdir, capture_output=True, text=True, timeout=timeout)
            parts: List[str] = []
            if result.stdout:
                parts.append(result.stdout)
            if result.stderr:
                parts.append(f"[stderr]\n{result.stderr}")
            parts.append(f"[exit code: {result.returncode}]")
            return "\n".join(parts)[:50_000]
        except subprocess.TimeoutExpired:
            return f"Error: command timed out after {timeout}s."
        except Exception as exc:
            return f"Error running command: {exc}"


class InstallPackageTool(Tool):
    name = "install_package"
    description = "Install a Python package via pip into the current environment."
    write = True

    def schema(self):
        return {"type": "object", "properties": {
            "package": {"type": "string", "description": "Package name (e.g. 'requests')."}},
            "required": ["package"]}

    def execute(self, package: str, workdir: str = ".") -> str:
        args = ["pip", "install"] + shlex.split(package)
        result = subprocess.run(args, cwd=workdir, capture_output=True, text=True, timeout=300)
        ok = result.returncode == 0
        tail = (result.stdout + result.stderr)[-2000:]
        return f"{'Installed' if ok else 'Failed to install'} '{package}'.\n{tail}"


def _run_git(workdir: str, *args: str, timeout: int = 30) -> str:
    """Run a git command safely (no shell) inside the working directory."""
    try:
        result = subprocess.run(
            ["git", "-C", workdir, *args],
            capture_output=True, text=True, timeout=timeout,
        )
    except FileNotFoundError:
        return "Error: git is not installed on this system."
    except Exception as exc:
        return f"Error running git: {exc}"
    out = (result.stdout or "").rstrip()
    err = (result.stderr or "").rstrip()
    if result.returncode != 0:
        detail = out or err or "not a git repository?"
        return f"git error ({result.returncode}): {detail}"
    if err:
        out = (out + "\n" if out else "") + err
    return out or "(clean)"


PROTECTED_PARTS = (".ioscode", "__pycache__", ".venv", "venv", "node_modules")
PROTECTED_NAMES = (".env", ".pem", ".key", "id_rsa", "id_ed25519", "config.json")


def _is_protected(rel_path: str) -> bool:
    low = rel_path.lower()
    if any(part in low for part in PROTECTED_PARTS):
        return True
    if any(low.endswith(nm) or low.endswith(nm + ".example") for nm in PROTECTED_NAMES):
        return True
    return False


class GitStatusTool(Tool):
    name = "git_status"
    description = ("Show git working-tree status: branch, short status, and diff stats. "
                   "Useful before committing or to see what changed.")

    def schema(self):
        return {"type": "object", "properties": {}, "required": []}

    def execute(self, workdir: str = ".") -> str:
        branch = _run_git(workdir, "rev-parse", "--abbrev-ref", "HEAD")
        if branch.startswith("git error"):
            branch = "(no commits yet)"
        status = _run_git(workdir, "status", "--short")
        stat = _run_git(workdir, "diff", "--stat")
        return f"branch: {branch}\nstatus:\n{status}\nunstaged diff:\n{stat}"


class GitDiffTool(Tool):
    name = "git_diff"
    description = "Show the current diff (working tree vs HEAD), optionally for one path or staged changes."

    def schema(self):
        return {"type": "object", "properties": {
            "path": {"type": "string", "description": "Optional file path to limit the diff to."},
            "staged": {"type": "boolean", "description": "Show staged (index) diff instead (default false)."},
        }, "required": []}

    def execute(self, path: Optional[str] = None, staged: bool = False, workdir: str = ".") -> str:
        args = ["diff"]
        if staged:
            args.append("--staged")
        if path:
            args += ["--", path]
        return _run_git(workdir, *args)


class GitCommitTool(Tool):
    name = "git_commit"
    description = ("Stage changed files and create a git commit with the given message. "
                   "With no paths, stages all non-sensitive changes (secrets/caches are skipped).")

    write = True

    def schema(self):
        return {"type": "object", "properties": {
            "message": {"type": "string", "description": "Commit message."},
            "paths": {"type": "array", "items": {"type": "string"},
                      "description": "Optional specific paths to stage (default: all safe changes)."},
        }, "required": ["message"]}

    def _stage_all(self, workdir: str) -> List[str]:
        out = _run_git(workdir, "status", "--porcelain=v1")
        paths: List[str] = []
        for line in out.splitlines():
            if len(line) < 4 or line.startswith("#") or line == "(clean)":
                continue
            raw = line[3:].strip().strip('"')
            if not raw:
                continue
            raw = raw.split(" -> ")[-1]
            if _is_protected(raw):
                continue
            paths.append(raw)
        return paths

    def execute(self, message: str, paths: Optional[List[str]] = None, workdir: str = ".") -> str:
        if not message or not message.strip():
            return "Error: a commit message is required."
        if paths:
            to_stage = [p for p in paths if not _is_protected(p)]
            if not to_stage:
                return "Error: all requested paths are protected (secrets/caches). Nothing to stage."
        else:
            to_stage = self._stage_all(workdir)
        if not to_stage:
            return "Error: nothing to stage or commit."
        add = _run_git(workdir, "add", "--", *to_stage)
        if add.startswith("git error"):
            return f"Error staging: {add}"
        commit = _run_git(workdir, "commit", "-m", message)
        if commit.startswith("git error"):
            return f"Error committing: {commit}"
        return f"Committed {len(to_stage)} path(s).\n{commit}"


class SearchIndexTool(Tool):
    name = "search_index"
    description = ("Ranked semantic-ish search across the whole working directory using a local "
                   "BM25 index (faster and broader than search_files). Returns top file paths "
                   "with matching line snippets.")

    def schema(self):
        return {"type": "object", "properties": {
            "query": {"type": "string", "description": "Natural-language or keyword query."},
            "top_k": {"type": "integer", "description": "Number of results (default 8)."},
        }, "required": ["query"]}

    def execute(self, query: str, top_k: int = 8, workdir: str = ".", index=None) -> str:
        if index is None:
            return "Error: code index not available."
        try:
            hits = index.search(query, top_k=top_k)
        except Exception as exc:
            return f"Error searching index: {exc}"
        if not hits:
            return f"No matches for '{query}' in the indexed files."
        lines = []
        for h in hits:
            snippet = " / ".join(h.snippet.splitlines()[:4])[:300]
            lines.append(f"  {h.path}:{h.line}: {snippet}")
        return "\n".join(lines)


class SpawnSubagentTool(Tool):
    name = "spawn_subagent"
    description = ("Delegate a self-contained read-only research/planning task to a nested "
                   "sub-agent and return its final report. The sub-agent may only read and "
                   "search - it cannot modify anything.")

    def schema(self):
        return {"type": "object", "properties": {
            "task": {"type": "string", "description": "The task for the sub-agent to complete."},
        }, "required": ["task"]}

    def execute(self, task: str, workdir: str = ".", parent_agent=None) -> str:
        if parent_agent is None:
            return "Error: subagent runner not available."
        return parent_agent._run_subagent(task)


class AddSkillTool(Tool):
    name = "add_skill"
    description = "Create a new reusable skill (a SKILL.md markdown file) loaded in future sessions."
    write = True

    def schema(self):
        return {"type": "object", "properties": {
            "name": {"type": "string", "description": "Skill identifier (snake_case)."},
            "description": {"type": "string", "description": "One-line summary."},
            "instructions": {"type": "string", "description": "Full SKILL.md content."},
        }, "required": ["name", "description", "instructions"]}

    def execute(self, name: str, description: str, instructions: str, workdir: str = ".", skill_manager=None) -> str:
        if skill_manager is None:
            return "Error: skill manager not available."
        return skill_manager.create_skill(name, description, instructions)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def register_many(self, tools: List[Tool]) -> None:
        for t in tools:
            self.register(t)

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def names(self) -> List[str]:
        return list(self._tools.keys())

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def schemas(self) -> List[Dict[str, Any]]:
        return [{"name": t.name, "description": t.description, "input_schema": t.schema()}
                for t in self._tools.values()]

    def write_tools(self) -> List[str]:
        return [t.name for t in self._tools.values() if t.write]

    def execute(self, name: str, arguments: Dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: unknown tool '{name}'."
        try:
            return tool.execute(**arguments)
        except TypeError as exc:
            return f"Error: invalid arguments for '{name}': {exc}"
        except Exception as exc:
            return f"Error executing '{name}': {exc}"


def default_tools() -> List[Tool]:
    return [ReadFileTool(), ListDirectoryTool(), SearchFilesTool(), SearchIndexTool(),
            SpawnSubagentTool(), GitStatusTool(), GitDiffTool(), GitCommitTool(),
            WriteFileTool(), EditFileTool(), RunCommandTool(), InstallPackageTool(),
            AddSkillTool()]


TOOL_CATALOG = {
    "read_file": "Read a file's contents (read-only)",
    "list_directory": "List files/folders in a directory (read-only)",
    "search_files": "Regex-search across files (read-only)",
    "search_index": "Ranked BM25 search over the whole repo (read-only)",
    "spawn_subagent": "Delegate a read-only task to a nested sub-agent (read-only)",
    "git_status": "Show git status + diff stats (read-only)",
    "git_diff": "Show the working-tree diff (read-only)",
    "git_commit": "Stage changed files and commit them (SYSTEM ACCESS)",
    "write_file": "Create or overwrite a file (SYSTEM ACCESS)",
    "edit_file": "Find-and-replace text inside a file (SYSTEM ACCESS)",
    "run_command": "Run an arbitrary shell command (SYSTEM ACCESS)",
    "install_package": "pip install a package (SYSTEM ACCESS)",
    "add_skill": "Save a new reusable skill to disk (SYSTEM ACCESS)",
}
