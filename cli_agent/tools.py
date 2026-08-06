"""
tools.py
========
Built-in tool system + ToolRegistry.

INBUILT ABILITIES:
  read-only (auto-approved): read_file, list_directory, search_files
  write/exec (require confirmation or blocked if system_access is off):
    write_file, edit_file, run_command, install_package, add_skill

All file tools are sandboxed to the configured working directory.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional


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
        regex = re.compile(pattern)
        matches: List[str] = []
        for root, _dirs, files_ in os.walk(dp):
            for fname in files_:
                if not fnmatch.fnmatch(fname, glob):
                    continue
                fp = Path(root) / fname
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
        result = subprocess.run(f"pip install {package}", shell=True, cwd=workdir, capture_output=True, text=True, timeout=300)
        ok = result.returncode == 0
        tail = (result.stdout + result.stderr)[-2000:]
        return f"{'Installed' if ok else 'Failed to install'} '{package}'.\n{tail}"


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
    return [ReadFileTool(), ListDirectoryTool(), SearchFilesTool(), WriteFileTool(),
            EditFileTool(), RunCommandTool(), InstallPackageTool(), AddSkillTool()]


TOOL_CATALOG = {
    "read_file": "Read a file's contents (read-only)",
    "list_directory": "List files/folders in a directory (read-only)",
    "search_files": "Regex-search across files (read-only)",
    "write_file": "Create or overwrite a file (SYSTEM ACCESS)",
    "edit_file": "Find-and-replace text inside a file (SYSTEM ACCESS)",
    "run_command": "Run an arbitrary shell command (SYSTEM ACCESS)",
    "install_package": "pip install a package (SYSTEM ACCESS)",
    "add_skill": "Save a new reusable skill to disk (SYSTEM ACCESS)",
}
