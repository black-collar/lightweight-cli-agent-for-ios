"""
agent.py
========
Core agentic loop with PLAN mode and BUILD mode, plus a global
system_access switch and hot-swappable provider/model.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from .providers import LLMProvider, LLMResponse, ToolCall, get_provider
from .skills import SkillManager
from .tools import Tool, ToolRegistry, default_tools


class Mode(str, Enum):
    PLAN = "plan"
    BUILD = "build"


def _system_prompt(mode: Mode, workdir: str, skill_catalog: str, tools_hint: str,
                    system_access: bool, extra_context: str = "") -> str:
    mode_desc = {
        Mode.PLAN: ("You are in PLAN MODE. You may explore the codebase with read-only "
                    "tools ONLY. Produce a clear, numbered implementation plan. "
                    "Do NOT write or modify any files. Do NOT run commands."),
        Mode.BUILD: ("You are in BUILD MODE. You have access to read tools, and to write/exec "
                     "tools if system access is enabled. Implement the task step by step. "
                     "Write code, run tests, and iterate until the task is complete."),
    }[mode]

    access_note = (
        "System access (file writes, shell commands, package installs) is "
        f"{'ENABLED' if system_access else 'DISABLED'}."
        + ("" if system_access else " You may only use read-only tools right now.")
    )

    base = f"""You are a senior software engineer and autonomous coding agent
operating in the directory: {workdir}

{mode_desc}
{access_note}

## Guidelines
- Break complex tasks into small, verifiable steps.
- Always read a file before editing it.
- After writing or editing code, run relevant tests or checks.
- If something fails, read the error, fix it, and re-run.
- Use the add_skill tool to save reusable procedures for the future.
- Be concise in your explanations; focus on action.

## {tools_hint}

## Skills
{skill_catalog}

To activate a skill for detailed instructions, include this exact line
on its own in your text response:
    ACTIVATE_SKILL: <skill_name>
"""
    if extra_context:
        base += f"\n## Active Context\n{extra_context}\n"
    return base


@dataclass
class AgentConfig:
    provider: str = "anthropic"
    model: Optional[str] = None
    max_iterations: int = 25
    max_tokens: int = 4096
    auto_approve: bool = False
    system_access: bool = True


class Agent:
    def __init__(self, config: Optional[AgentConfig] = None, workdir: Optional[str] = None,
                 provider: Optional[LLMProvider] = None, tools: Optional[List[Tool]] = None,
                 skill_manager: Optional[SkillManager] = None,
                 code_index: Optional[Any] = None, memory: Optional[Any] = None,
                 subagent_depth: int = 0):
        self.config = config or AgentConfig()
        self.workdir = workdir or os.getcwd()
        self.provider = provider or get_provider(provider=self.config.provider, model=self.config.model)
        self.registry = ToolRegistry()
        self.registry.register_many(tools or default_tools())
        self.skills = skill_manager or SkillManager()

        self.code_index = code_index
        self.memory = memory
        self._subagent_depth = subagent_depth

        self.history: List[Dict[str, Any]] = []
        self.mode: Mode = Mode.BUILD
        self.total_usage: Dict[str, int] = {"input": 0, "output": 0}

        self.on_text: Callable[[str], None] = lambda s: print(s, end="", flush=True)
        self.on_tool_start: Callable[[str, Dict], None] = lambda n, a: None
        self.on_tool_end: Callable[[str, str, Dict], None] = lambda n, r, a: None
        self.on_permission: Callable[[str, Dict], bool] = lambda n, a: True

        self._extra_context: str = ""
        self._retrieved_context: str = ""

    def switch_provider(self, provider: LLMProvider) -> None:
        self.provider = provider
        self.config.provider = provider.name
        self.config.model = provider.model

    def set_system_access(self, enabled: bool) -> None:
        self.config.system_access = enabled

    def set_mode(self, mode: Mode) -> None:
        self.mode = mode

    def _visible_tool_schemas(self) -> List[Dict[str, Any]]:
        write_names = set(self.registry.write_tools())
        if self.mode is Mode.PLAN or not self.config.system_access:
            return [t for t in self.registry.schemas() if t["name"] not in write_names]
        return self.registry.schemas()

    def _system(self) -> str:
        write_names = self.registry.write_tools()
        visible = self._visible_tool_schemas()
        if self.mode is Mode.PLAN or not self.config.system_access:
            tools_hint = "Tools available (read-only): " + ", ".join(s["name"] for s in visible)
        else:
            tools_hint = (f"Read-only tools: always available. "
                          f"Write/exec tools ({', '.join(write_names)}): "
                          f"require user permission unless auto-approve is on.")
        return _system_prompt(
            mode=self.mode, workdir=self.workdir, skill_catalog=self.skills.skill_catalog(),
            tools_hint=tools_hint, system_access=self.config.system_access,
            extra_context="\n\n".join(filter(None, [self._extra_context,
                                                    self._retrieved_context])),
        )

    def clear_history(self) -> None:
        self.history.clear()
        self._extra_context = ""
        self._retrieved_context = ""

    def _ensure_index(self):
        """Lazily build the BM25 codebase index once per agent."""
        if self.code_index is None:
            from .index import build_index
            self.code_index = build_index(self.workdir)
        return self.code_index

    def _relevant_context(self, query: str) -> str:
        """Inject top-matching files (index) + recalled past sessions (memory)."""
        blocks: List[str] = []

        index = self._ensure_index()
        if index is not None and index.built:
            try:
                hits = index.search(query, top_k=3)
                file_lines = ["<relevant-files>"]
                for h in hits:
                    head = " | ".join(h.snippet.splitlines()[:12])[:900]
                    file_lines.append(f"- {h.path}: {head}")
                file_lines.append("</relevant-files>")
                blocks.append("\n".join(file_lines))
            except Exception:
                pass

        if self.memory is not None:
            try:
                mem = self.memory.context_for(query, workdir=self.workdir)
                if mem:
                    blocks.append(mem)
            except Exception:
                pass

        return "\n".join(blocks)

    def _run_subagent(self, task: str) -> str:
        if self._subagent_depth >= 2:
            return "Error: subagent nesting limit reached (max depth 2)."
        try:
            sub = Agent(
                config=AgentConfig(
                    provider=self.config.provider,
                    model=self.config.model,
                    system_access=False,
                    auto_approve=True,
                    max_iterations=8,
                ),
                workdir=self.workdir,
                provider=self.provider,
                skill_manager=self.skills,
                code_index=self.code_index,
                subagent_depth=self._subagent_depth + 1,
            )
            sub.on_text = lambda s: None
            sub.set_mode(Mode.PLAN)
            report = sub.run(task)
            return report[:4_000]
        except Exception as exc:
            return f"Error running subagent: {exc}"

    def _add_user(self, text: str) -> None:
        self.history.append({"role": "user", "content": text})

    def _add_assistant(self, resp: LLMResponse) -> None:
        self.history.append(self.provider.make_assistant_message(resp))

    def _add_tool_result(self, tool_call_id: str, content: str) -> None:
        self.history.append(self.provider.make_tool_result_message(tool_call_id, content))

    @staticmethod
    def _extract_skill_request(text: str) -> Optional[str]:
        if not text:
            return None
        marker = "ACTIVATE_SKILL:"
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(marker):
                return stripped[len(marker):].strip()
        return None

    def run(self, user_input: str) -> str:
        self._add_user(user_input)
        self._retrieved_context = self._relevant_context(user_input)
        tools = self._visible_tool_schemas()
        system = self._system()

        for _ in range(1, self.config.max_iterations + 1):
            resp = self.provider.chat(messages=self.history, system=system, tools=tools,
                                       max_tokens=self.config.max_tokens)

            for k in ("input", "output"):
                self.total_usage[k] += resp.usage.get(k, 0)

            if resp.text:
                self.on_text(resp.text)

            skill_name = self._extract_skill_request(resp.text)
            if skill_name:
                skill = self.skills.load(skill_name)
                if skill:
                    self._extra_context += "\n\n" + skill.to_context_block()
                    self._add_assistant(resp)
                    self._add_user(f"Skill '{skill_name}' activated. Follow its instructions and continue.")
                else:
                    self._add_assistant(resp)
                    self._add_user(f"Skill '{skill_name}' not found. Available: "
                                   f"{', '.join(self.skills.list_names()) or 'none'}. Continue without it.")
                system = self._system()
                tools = self._visible_tool_schemas()
                continue

            self._add_assistant(resp)

            if not resp.wants_tool:
                if self.memory is not None:
                    try:
                        self.memory.add(self.workdir, user_input, resp.text)
                    except Exception:
                        pass
                return resp.text

            for tc, result in zip(resp.tool_calls, self._execute_tool_batch(resp.tool_calls)):
                self._add_tool_result(tc.id, result)

            system = self._system()
            tools = self._visible_tool_schemas()

        return "\n[Max iterations reached - stopping.]"

    def _execute_tool_call(self, tc: ToolCall) -> str:
        tool = self.registry.get(tc.name)
        self.on_tool_start(tc.name, tc.arguments)

        if tool is None:
            result = f"Error: tool '{tc.name}' does not exist."
            self.on_tool_end(tc.name, result, tc.arguments)
            return result

        if tool.write and not self.config.system_access:
            result = "Blocked: system access is currently disabled (use /system on to enable)."
            self.on_tool_end(tc.name, result, tc.arguments)
            return result

        if tool.write and not self.config.auto_approve:
            allowed = self.on_permission(tc.name, tc.arguments)
            if not allowed:
                result = "Permission denied by user."
                self.on_tool_end(tc.name, result, tc.arguments)
                return result

        kwargs = dict(tc.arguments)
        if "workdir" not in kwargs:
            kwargs["workdir"] = self.workdir
        if tc.name == "add_skill":
            kwargs["skill_manager"] = self.skills
        if tc.name == "search_index":
            kwargs["index"] = self._ensure_index()
        if tc.name == "spawn_subagent":
            kwargs["parent_agent"] = self

        result = self.registry.execute(tc.name, kwargs)
        self.on_tool_end(tc.name, result, tc.arguments)
        return result

    def _is_parallel_safe(self, tc: ToolCall) -> bool:
        """Read-only calls that touch no shared mutable state can run in threads."""
        if tc.name in ("add_skill", "spawn_subagent"):
            return False
        tool = self.registry.get(tc.name)
        return not (tool and tool.write)

    def _execute_tool_batch(self, calls: List[ToolCall]) -> List[str]:
        """Run independent read-only tool calls in parallel, write calls sequentially."""
        results: List[Optional[str]] = [None] * len(calls)
        parallel = [i for i, tc in enumerate(calls) if self._is_parallel_safe(tc)]
        if parallel:
            try:
                with ThreadPoolExecutor(max_workers=min(4, len(parallel))) as pool:
                    futures = {i: pool.submit(self._execute_tool_call, calls[i]) for i in parallel}
                    for i, fut in futures.items():
                        results[i] = fut.result()
            except Exception as exc:
                for i in parallel:
                    if results[i] is None:
                        results[i] = f"Error executing '{calls[i].name}': {exc}"
        for i, tc in enumerate(calls):
            if i in parallel:
                continue
            results[i] = self._execute_tool_call(tc)
        return [r or "" for r in results]

    @property
    def model_name(self) -> str:
        return self.provider.model

    @property
    def provider_name(self) -> str:
        return self.provider.name

    def usage_report(self) -> str:
        u = self.total_usage
        return (f"Provider: {self.provider_name} | Model: {self.model_name} | "
                f"Tokens in: {u.get('input', 0)} | Tokens out: {u.get('output', 0)} | "
                f"System access: {'ON' if self.config.system_access else 'OFF'}")
