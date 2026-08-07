"""
cli.py
======
Interactive REPL for the ioscode package.

Slash commands (recognized at the prompt):
  /help                              Show help
  /connect <provider> <key> [base]   Save an API key (and optional base URL)
  /provider [name]                   Show or switch provider (anthropic|openai)
  /model [name]                      Show or switch model for current provider
  /plan                              Switch to PLAN mode (read-only)
  /build                             Switch to BUILD mode (read+write+exec)
  /system on|off                     Toggle system access (write/exec tools)
  /approve on|off                    Toggle auto-approve (skip y/N prompts)
  /skills                            List installed skills
  /skill ...                         Manage skills (list/install/remove/show)
  /session ...                       Manage conversations (list/new/resume/delete)
  /memory                            Show / search / clear long-term memory
  /verbose on|off                    Expand / collapse tool activity (or Ctrl+O)
  /status                            Show provider/model/mode/access/tokens
  /clear                             Clear conversation history
  /usage                             Print token usage so far
  /exit | /quit                      Leave the REPL

Anything else typed at the prompt is sent to the agent as a user message.
Tool activity is collapsed by default; press Ctrl+O while typing to expand it.
"""

from __future__ import annotations

import os
import shlex
import sys
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from .agent import Agent, AgentConfig, Mode
from .config import ConfigStore, KNOWN_MODELS
from .memory import MemoryStore
from .providers import ProviderError, get_provider as build_provider, list_models_for
from .session import SESSION_MAX_MESSAGES, SessionManager
from .ui import read_line
from . import __version__

console = Console()
app = typer.Typer(add_completion=False, help="ioscode: agentic coding CLI for iOS/iPad and desktop.")


ASCII_LOGO = r""" _                         _      
(_) ___  ___  ___ ___   __| | ___ 
| |/ _ \/ __|/ __/ _ \ / _` |/ _ \
| | (_) \__ \ (_| (_) | (_| |  __/
|_|\___/|___/\___\___/ \__,_|\___|
                                  """


def _friendly_error(exc: Exception) -> None:
    """Render provider failures as a clean, human-readable panel."""
    if not isinstance(exc, ProviderError):
        console.print(f"[red]error:[/red] {exc}")
        return

    titles = {
        400: "Bad request",
        401: "API key not accepted",
        403: "Access denied",
        404: "Not found",
        408: "Request timed out",
        429: "Usage limit reached",
    }
    title = titles.get(exc.status, "Provider error" if exc.status >= 500 else f"Error {exc.status}")

    grid = Table(show_header=False, box=None, padding=(0, 1))
    grid.add_column(style="bold cyan", justify="right", min_width=10)
    grid.add_column()
    grid.add_row("what", exc.hint)
    if exc.provider_message:
        grid.add_row("provider", f"[dim]{exc.provider_message}[/dim]")
    grid.add_row("try", exc.next_step)
    console.print(Panel(grid, title=f"[bold yellow]{title}[/bold yellow]",
                        border_style="yellow", padding=(0, 1)))


def print_banner() -> None:
    """Render the ioscode wordmark in color."""
    lines = ASCII_LOGO.rstrip("\n").splitlines()
    for i, line in enumerate(lines):
        if i == 0:
            console.print(line, style="bold bright_cyan")
        else:
            console.print(line, style="cyan")
    console.print(f"[dim]ioscode {__version__}  ·  agentic coding CLI for iOS/iPad (iSH) & desktop[/dim]")
    console.print()


KNOWN_PROVIDERS = {
    "anthropic": {
        "description": "Anthropic Claude (official API)",
        "base_url": "https://api.anthropic.com",
        "key_hint": "sk-ant-...",
        "key_required": True,
    },
    "openai": {
        "description": "OpenAI (official API)",
        "base_url": "https://api.openai.com/v1",
        "key_hint": "sk-...",
        "key_required": True,
    },
    "openrouter": {
        "description": "OpenRouter (hundreds of models, one key)",
        "base_url": "https://openrouter.ai/api/v1",
        "key_hint": "sk-or-v1-...",
        "key_required": True,
    },
    "ollama": {
        "description": "Ollama (local, free)",
        "base_url": "http://localhost:11434/v1",
        "key_hint": "(none - press Enter)",
        "key_required": False,
    },
    "ollama-cloud": {
        "description": "Ollama Cloud",
        "base_url": "https://api.ollama.com/v1",
        "key_hint": "sk-...",
        "key_required": True,
    },
    "together": {
        "description": "Together AI",
        "base_url": "https://api.together.xyz/v1",
        "key_hint": "sk-...",
        "key_required": True,
    },
    "groq": {
        "description": "Groq (fast inference)",
        "base_url": "https://api.groq.com/openai/v1",
        "key_hint": "gsk_...",
        "key_required": True,
    },
    "deepseek": {
        "description": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "key_hint": "sk-...",
        "key_required": True,
    },
    "mistral": {
        "description": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "key_hint": "sk-...",
        "key_required": True,
    },
    "xai": {
        "description": "xAI (Grok)",
        "base_url": "https://api.x.ai/v1",
        "key_hint": "xai-...",
        "key_required": True,
    },
    "custom": {
        "description": "Any OpenAI-compatible endpoint (bring your own URL)",
        "base_url": None,
        "key_hint": "your key",
        "key_required": False,
    },
}


def _ask(text: str, default: Optional[str] = None, password: bool = False) -> str:
    """Safe prompt that never returns None; falls back to default on empty/EOF."""
    try:
        val = Prompt.ask(text, console=console, default=default, password=password)
    except (EOFError, KeyboardInterrupt):
        val = None
    return (val or default or "").strip()


def _pick_numbered(console, prompt: str, options: list[str], allow_text: bool = True) -> str:
    """Show a numbered list and let the user pick by number or type a value."""
    while True:
        raw = _ask(prompt)
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(options):
                return options[idx - 1]
            console.print(f"  [red]Number out of range (1-{len(options)}).[/red]")
        elif allow_text:
            return raw
        else:
            console.print(f"  [red]Pick a number from 1-{len(options)}.[/red]")


class Session:
    def __init__(self, workdir: str) -> None:
        self.workdir = workdir
        self.cfg = ConfigStore()
        self.sessions = SessionManager()
        self.session = self.sessions.create(self.workdir)
        self.verbose = False
        self._input_history: list[str] = []
        self._build_agent()

    def _build_agent(self) -> None:
        old = getattr(self, "agent", None)
        provider_name = self.cfg.settings.default_provider
        model = self.cfg.get_model(provider_name)
        api_key = self.cfg.get_key(provider_name)
        base_url = self.cfg.get_base_url(provider_name)

        if not api_key and not base_url:
            console.print(
                Panel(
                    f"[yellow]No API key configured for [bold]{provider_name}[/bold].[/yellow]\n"
                    f"Run:  [cyan]/setup[/cyan] or [cyan]/connect {provider_name} <your-key>[/cyan]\n"
                    f"Or set the [cyan]{provider_name.upper()}_API_KEY[/cyan] env var.",
                    title="Not connected",
                    border_style="yellow",
                )
            )

        try:
            provider = build_provider(
                provider=provider_name,
                model=model,
                base_url=base_url,
                api_key=api_key,
            )
        except Exception as exc:
            console.print(f"[red]Failed to initialize provider: {exc}[/red]")
            raise typer.Exit(code=1)

        self.provider_name = provider_name
        self.model_name = model
        self.memory = MemoryStore()
        self.agent = Agent(
            config=AgentConfig(
                provider=provider_name,
                model=model,
                system_access=self.cfg.settings.system_access,
                auto_approve=self.cfg.settings.auto_approve,
            ),
            workdir=self.workdir,
            provider=provider,
            memory=self.memory,
        )

        if old is not None:
            self.agent.history = list(old.history)
            self.agent.mode = old.mode
            self.agent.total_usage = dict(old.total_usage)
            self.agent._extra_context = old._extra_context
            self.agent._retrieved_context = old._retrieved_context
            self.agent.code_index = old.code_index

        self.agent.on_permission = self._ask_permission
        self.agent.on_tool_start = self._on_tool_start
        self.agent.on_tool_end = self._on_tool_end

    @staticmethod
    def _render_args(args: dict, limit: int = 300) -> str:
        parts = []
        for k, v in args.items():
            if k == "workdir":
                continue
            if isinstance(v, str) and len(v) > 80 and k in (
                    "content", "instructions", "new_text", "old_text", "text"):
                parts.append(f"{k}=<{len(v)} chars>")
            elif isinstance(v, (dict, list)):
                parts.append(f"{k}=<{len(v)} items>")
            else:
                parts.append(f"{k}={v!r}")
        rendered = ", ".join(parts)
        return rendered if len(rendered) <= limit else rendered[:limit] + "…"

    def _ask_permission(self, name: str, args: dict) -> bool:
        rendered = self._render_args(args)
        if self.agent.config.auto_approve:
            console.print(f"  [dim]auto-approved:[/dim] [bold]{name}[/bold]({rendered})")
            return True
        return Confirm.ask(
            f"  [yellow]?[/yellow] Allow [bold]{name}[/bold]({rendered})?",
            default=False,
            console=console,
        )

    @staticmethod
    def _brief_tool(name: str, args: dict) -> str:
        for key in ("path", "command", "query", "package", "message", "task", "pattern", "name"):
            value = args.get(key)
            if isinstance(value, str) and value.strip():
                return f"{name} {value.replace(chr(10), ' ').strip()[:40]}"
        return name

    def _on_tool_start(self, name: str, args: dict) -> None:
        if not self.verbose:
            return
        rendered = self._render_args(args)
        console.print(f"\n  [blue]▶[/blue] [bold]{name}[/bold]({rendered})", highlight=False)

    def _on_tool_end(self, name: str, result: str, args: dict) -> None:
        if not self.verbose:
            console.print(f"  [dim]⚙ {self._brief_tool(name, args)} ✓[/dim]", highlight=False)
            return
        snippet = result if len(result) <= 400 else result[:400] + "\n  …[truncated]"
        console.print(f"  [green]✓[/green] {name} →\n{snippet}", highlight=False)

    def _toggle_verbose(self) -> None:
        self.verbose = not self.verbose
        console.print(f"[dim]verbose tool output {'ON' if self.verbose else 'OFF'}"
                      f" — press Ctrl+O to switch back[/dim]")

    def show_help(self) -> None:
        """Render /help as grouped panels instead of one flat text dump."""

        def section(title: str, rows: list[tuple[str, str]]) -> None:
            table = Table(show_header=False, box=None, padding=(0, 1))
            table.add_column(style="bold cyan", no_wrap=True)
            table.add_column()
            for cmd, desc in rows:
                table.add_row(cmd, desc)
            console.print(Panel(table, title=title, border_style="cyan", padding=(0, 1)))

        console.print(Panel.fit(
            "Type a message and the agent will code for you. Slash commands "
            "are grouped below by category.",
            border_style="cyan",
        ))
        console.print()
        section("Chat", [
            ("/help", "Show this help"),
            ("/clear", "Clear conversation history"),
            ("/exit  /quit", "Leave the REPL"),
        ])
        console.print()
        section("Modes & access", [
            ("/plan", "PLAN mode — read-only (no writes or commands)"),
            ("/build", "BUILD mode — full write & exec access"),
            ("/system on|off", "Enable / disable write & exec tools"),
            ("/approve on|off", "Auto-approve file-write / shell prompts"),
        ])
        console.print()
        section("Provider & model", [
            ("/setup", "Step-by-step configuration wizard"),
            ("/connect <provider> <key> <base>", "Save an API key for any provider"),
            ("/provider <name>", "Show or switch provider"),
            ("/model <name>", "Show or switch model"),
            ("/models <provider>", "List models a provider offers"),
            ("/status", "Show provider, mode, session & token usage"),
            ("/usage", "Print token usage so far"),
        ])
        console.print()
        section("Sessions, memory & skills", [
            ("/session", "list | new | resume <n> | delete <n>  (numbers = # from list)"),
            ("/skill", "install <path-or-url> | show <name> | remove <name> | list"),
            ("/skills", "List installed skills"),
            ("/memory", "show | search <query> | clear"),
        ])
        console.print()
        section("Editing keys", [
            ("Ctrl+O", "Expand / collapse tool activity"),
            ("↑/↓", "History  ·  ←/→ move cursor"),
            ("Home/End (Ctrl+A/E)", "Jump to start / end of line"),
            ("Ctrl+U", "Clear the line  ·  Ctrl+L clear screen"),
            ("Ctrl+C / Ctrl+D", "Interrupt / exit (on an empty line)"),
        ])
        console.print()

    def _save_session(self) -> None:
        sid = self.session.get("id")
        if not sid:
            return
        self.session = self.sessions.update(sid, self.agent.history, self.workdir)

    def _list_sessions(self) -> None:
        recs = self.sessions.list()
        if not recs:
            console.print("[dim]No saved sessions yet. Your conversation is saved "
                          "automatically after each turn.[/dim]")
            return
        table = Table(title=f"sessions ({len(recs)})", header_style="bold cyan")
        table.add_column("#", style="dim", justify="right")
        table.add_column("id", style="cyan", max_width=22)
        table.add_column("title", max_width=38)
        table.add_column("turns", justify="right")
        table.add_column("updated (UTC)", max_width=17)
        for i, rec in enumerate(recs, 1):
            marker = "  ← current" if rec.get("id") == self.session.get("id") else ""
            table.add_row(
                str(i),
                rec.get("id", "?"),
                (rec.get("title", "") or "")[:38] + marker,
                str(rec.get("turns", 0)),
                (rec.get("updated", "") or "")[:16],
            )
        console.print(table)
        console.print("[dim]resume: /session resume <n>   new: /session new   "
                      "delete: /session delete <n>  (n = # above, or paste the id)[/dim]")

    def _resolve_session(self, key: str):
        """Return a session record for a numeric index (from /session list) or an id."""
        if key.isdigit():
            recs = self.sessions.list()
            idx = int(key)
            if 1 <= idx <= len(recs):
                return recs[idx - 1]
            return None
        return self.sessions.load(key)

    def show_status(self) -> None:
        table = Table(show_header=False, box=None)
        table.add_column(style="bold cyan")
        table.add_column()
        table.add_row("provider", self.provider_name)
        table.add_row("model", self.model_name)
        table.add_row("mode", self.agent.mode.value)
        table.add_row("system access", "ON" if self.agent.config.system_access else "OFF")
        table.add_row("auto-approve", "ON" if self.agent.config.auto_approve else "OFF")
        table.add_row("working dir", self.workdir)
        table.add_row("session", f"{self.session.get('id', '-')} ({self.session.get('turns', 0)} turns)")
        u = self.agent.total_usage
        table.add_row("tokens in/out", f"{u.get('input', 0)} / {u.get('output', 0)}")
        if self.agent.code_index is not None:
            table.add_row("code index", self.agent.code_index.status())
        table.add_row("memory", f"{self.memory.count()} past turns saved")
        for prov, status in self.cfg.redacted_status().items():
            table.add_row(f"{prov} key", status)
        console.print(Panel(table, title="status", border_style="cyan"))

    def show_skills(self) -> None:
        names = self.agent.skills.list_names()
        if not names:
            console.print("[dim]No skills installed. The agent can create one with the add_skill tool.[/dim]")
            return
        for n in names:
            sk = self.agent.skills.load(n)
            if sk:
                console.print(f"  [cyan]{n}[/cyan] — {sk.description}")

    def cmd_memory(self, parts: list[str]) -> None:
        sub = parts[0].lower() if parts else "show"
        if sub == "clear":
            self.memory.clear()
            console.print("[green]Memory cleared.[/green]")
            return
        if sub == "search" and len(parts) >= 2:
            query = " ".join(parts[1:])
            hits = self.memory.search(query, top_k=4, workdir=self.workdir)
            if not hits:
                console.print("[dim]No matching past sessions.[/dim]")
                return
            for e in hits:
                console.print(f"  [cyan][{e.get('ts', '?')}][/cyan] {e.get('query', '')[:120]}")
                resp = e.get("response", "").replace("\n", " ")[:200]
                console.print(f"    [dim]→ {resp}[/dim]")
            return
        total = self.memory.count()
        console.print(f"[bold]{total}[/bold] past turns saved (workdir: [cyan]{self.workdir}[/cyan])")
        for e in self.memory.recent(3):
            console.print(f"  [cyan][{e.get('ts', '?')}][/cyan] {e.get('query', '')[:120]}")
        console.print("[dim]usage: /memory | /memory search <query> | /memory clear[/dim]")

    def cmd_session(self, parts: list[str]) -> None:
        sub = parts[0].lower() if parts else "list"
        if sub in ("list", "ls"):
            self._list_sessions()
            return
        if sub == "new":
            self.agent.clear_history()
            self.session = self.sessions.create(self.workdir)
            console.print("[green]Started a fresh session. Your previous conversation "
                          "is still saved — /session to list.[/green]")
            return
        if sub == "resume":
            key = parts[1] if len(parts) >= 2 else ""
            if not key:
                recs = self.sessions.list()
                if not recs:
                    console.print("[dim]No saved sessions yet.[/dim]")
                    return
                self._list_sessions()
                key = _pick_numbered(console, "  Select a session to resume (number)",
                                     [str(i) for i in range(1, len(recs) + 1)],
                                     allow_text=False)
            rec = self._resolve_session(key)
            if not rec:
                console.print(f"[red]Session '{key}' not found.[/red] Use /session to list.")
                return
            sid = rec.get("id")
            self.agent.clear_history()
            self.agent.history = list(rec.get("history") or [])
            self.session = rec
            console.print(f"[green]Resumed [bold]{sid}[/bold] — {rec.get('title', '')} "
                          f"({len(self.agent.history)} messages in context).[/green]")
            console.print("[dim]Continue as usual; every turn is saved to this session.[/dim]")
            return
        if sub == "delete":
            if len(parts) < 2:
                console.print("[red]usage:[/red] /session delete <n>   (n = # from /session list)")
                return
            key = parts[1]
            rec = self._resolve_session(key)
            if not rec:
                console.print(f"[red]Session '{key}' not found.[/red] Use /session to list.")
                return
            sid = rec.get("id")
            if self.sessions.delete(sid):
                if sid == self.session.get("id"):
                    self.agent.clear_history()
                    self.session = self.sessions.create(self.workdir)
                console.print(f"[green]Deleted session {sid}.[/green]")
            else:
                console.print(f"[red]Session '{sid}' not found.[/red]")
            return
        console.print(f"[red]unknown /session arg:[/red] {sub}.")
        console.print("[dim]usage: /session | /session list | /session new | "
                      "/session resume <n> | /session delete <n>[/dim]")

    def cmd_skill(self, parts: list[str]) -> None:
        sub = parts[0].lower() if parts else "list"
        if sub in ("list", "ls"):
            self.show_skills()
            return
        if sub == "install":
            if len(parts) < 2:
                console.print("[red]usage:[/red] /skill install <path-or-url>")
                console.print("[dim]examples:[/dim]")
                console.print("  /skill install ~/.agents/skills/caveman")
                console.print("  /skill install ./my-skill/SKILL.md")
                console.print("  /skill install https://raw.githubusercontent.com/org/repo/main/skills/foo/SKILL.md")
                return
            source = " ".join(parts[1:])
            console.print(f"[dim]Installing skill from {source}…[/dim]")
            msg = self.agent.skills.install(source)
            if msg.lower().startswith(("error", "fetch")):
                console.print(f"[red]{msg}[/red]")
            else:
                console.print(f"[green]{msg}[/green]")
            return
        if sub in ("remove", "delete", "rm"):
            if len(parts) < 2:
                console.print("[red]usage:[/red] /skill remove <name>")
                return
            console.print(self.agent.skills.delete_skill(parts[1]))
            return
        if sub == "show":
            if len(parts) < 2:
                console.print("[red]usage:[/red] /skill show <name>")
                return
            skill = self.agent.skills.load(parts[1])
            if not skill:
                console.print(f"[red]Skill '{parts[1]}' not found.[/red]")
                return
            console.print(Panel(Markdown(skill.instructions),
                                title=f"skill: {skill.name}",
                                subtitle=skill.description or None,
                                border_style="cyan"))
            return
        if sub == "dir":
            console.print(str(self.agent.skills.dir))
            return
        console.print(f"[red]unknown /skill arg:[/red] {sub}.")
        console.print("[dim]usage: /skill | /skill list | /skill install <path-or-url> | "
                      "/skill show <name> | /skill remove <name> | /skill dir[/dim]")

    def cmd_verbose(self, parts: list[str]) -> None:
        if not parts or parts[0] not in ("on", "off"):
            self.verbose = not self.verbose
        else:
            self.verbose = parts[0] == "on"
        console.print(f"[green]verbose tool output {'ON' if self.verbose else 'OFF'}[/green]")
        console.print("[dim]press Ctrl+O at any prompt to toggle quickly[/dim]")

    def cmd_connect(self, parts: list[str]) -> None:
        if len(parts) < 2:
            console.print("[red]usage:[/red] /connect <provider> <api_key> [base_url]")
            console.print("[dim]examples:[/dim]")
            console.print("  /connect anthropic sk-ant-...")
            console.print("  /connect openai sk-...")
            console.print("  /connect openrouter sk-or-... https://openrouter.ai/api/v1")
            console.print("  /connect ollama http://localhost:11434/v1")
            return
        provider, key = parts[0].lower(), parts[1]
        base_url = parts[2] if len(parts) >= 3 else None

        # For non-Anthropic, non-OpenAI providers, a base_url is required
        # (unless one is already saved or in env).
        if provider not in ("anthropic", "openai") and not base_url:
            existing = self.cfg.get_base_url(provider)
            if existing:
                base_url = existing
            else:
                base_url = _ask(
                    f"  [cyan]base_url[/cyan] for [bold]{provider}[/bold] "
                    f"(e.g. https://openrouter.ai/api/v1)",
                ) or None

        self.cfg.set_key(provider, key, base_url)
        self.cfg.set_default_provider(provider)
        self._build_agent()
        msg = f"[green]Connected to [bold]{provider}[/bold][/green]"
        if base_url:
            msg += f"\n  base_url: [dim]{base_url}[/dim]"
        msg += f"\n  model:    [bold]{self.model_name}[/bold]"
        console.print(msg)

    def cmd_provider(self, parts: list[str]) -> None:
        if not parts:
            console.print(f"current: [bold]{self.provider_name}[/bold]")
            stored = sorted(self.cfg.settings.api_keys)
            console.print("connected providers: " + (", ".join(stored) if stored else "(none)"))
            return
        name = parts[0].lower()
        if not self.cfg.get_key(name):
            console.print(f"[yellow]No API key for {name} yet. Use /connect {name} <key> first.[/yellow]")
        self.cfg.set_default_provider(name)
        self._build_agent()
        console.print(f"[green]Switched to {name} ({self.model_name})[/green]")

    def cmd_models(self, parts: list[str]) -> None:
        provider = (parts[0].lower() if parts else self.provider_name)
        api_key = self.cfg.get_key(provider)
        base_url = self.cfg.get_base_url(provider)
        if not api_key:
            console.print(f"[yellow]No API key for {provider}. Use /connect {provider} <key> first.[/yellow]")
            return
        console.print(f"[dim]Fetching models from [bold]{provider}[/bold]…[/dim]")
        try:
            models = list_models_for(provider, api_key=api_key, base_url=base_url)
        except Exception as exc:
            _friendly_error(exc)
            return
        if not models:
            console.print(f"[yellow]Provider '{provider}' returned no models.[/yellow]")
            return
        table = Table(title=f"{provider} models", show_lines=False, header_style="bold cyan")
        table.add_column("#", style="dim")
        table.add_column("model id")
        for i, m in enumerate(models, 1):
            marker = "  [green](current)[/green]" if m == self.cfg.get_model(provider) else ""
            table.add_row(str(i), m + marker)
        console.print(table)
        console.print(f"[dim]{len(models)} model(s). Use /model <id> to switch.[/dim]")

    def cmd_model(self, parts: list[str]) -> None:
        if not parts:
            current = self.cfg.get_model(self.provider_name)
            console.print(f"current: [bold]{current}[/bold]")
            known = KNOWN_MODELS.get(self.provider_name, [])
            if known:
                console.print("known: " + ", ".join(known))
            return
        model = parts[0]
        self.cfg.set_model(self.provider_name, model)
        self._build_agent()
        console.print(f"[green]Model set to {model}[/green]")

    def cmd_toggle(self, parts: list[str], what: str) -> None:
        if not parts or parts[0] not in ("on", "off"):
            console.print(f"[red]usage:[/red] /{what} on|off")
            return
        enabled = parts[0] == "on"
        if what == "system":
            self.cfg.toggle_system_access(enabled)
            self.agent.set_system_access(enabled)
        elif what == "approve":
            self.cfg.toggle_auto_approve(enabled)
            self.agent.config.auto_approve = enabled
        console.print(f"[green]{what} access = {'ON' if enabled else 'OFF'}[/green]")

    def cmd_mode(self, mode: Mode) -> None:
        self.agent.set_mode(mode)
        self._build_agent()
        console.print(f"[green]Mode = {mode.value.upper()}[/green]")

    def setup_wizard(self) -> None:
        """Interactive step-by-step configuration of a provider."""
        cfg = self.cfg
        console.print(Panel.fit(
            "[bold]Setup wizard[/bold]  ·  configure your AI provider step by step",
            border_style="cyan",
        ))
        console.print()

        # ---------- step 1: pick provider ----------
        console.print("[bold cyan]Step 1/4 — choose your AI provider[/bold cyan]")
        names = list(KNOWN_PROVIDERS)
        for i, name in enumerate(names, 1):
            info = KNOWN_PROVIDERS[name]
            console.print(f"  [bold]{i:>2}[/bold]) [cyan]{name:<14}[/cyan] {info['description']}")
        console.print()
        provider = _pick_numbered(console, "  Select provider", names, allow_text=True)
        if provider not in KNOWN_PROVIDERS:
            console.print(f"[red]Unknown provider '{provider}'. Aborting setup.[/red]")
            return
        info = KNOWN_PROVIDERS[provider]

        # ---------- step 2: api key ----------
        console.print(f"\n[bold cyan]Step 2/4 — API key for [bold]{provider}[/bold][/bold cyan]")
        existing = cfg.get_key(provider) or ""
        if existing:
            console.print(f"  [dim]Key already saved ({existing[:6]}...{existing[-4:]}). Press Enter to keep it.[/dim]")
        key = _ask(f"  API key {info['key_hint']}", default=existing or None, password=True)
        if not key and info["key_required"] and not existing:
            console.print("[yellow]  No key entered. You can still continue — set it later with /connect.[/yellow]")

        # ---------- step 3: base url ----------
        console.print(f"\n[bold cyan]Step 3/4 — base URL for [bold]{provider}[/bold][/bold cyan]")
        default_url = info["base_url"] or cfg.get_base_url(provider) or ""
        hint = f" (Enter for {default_url})" if default_url else ""
        base_url = _ask(f"  base URL{hint}", default=default_url or None) or default_url or None
        if provider == "custom" and not base_url:
            console.print("[red]  A base URL is required for a custom provider. Aborting setup.[/red]")
            return

        cfg.set_key(provider, key, base_url)
        cfg.set_default_provider(provider)

        # ---------- step 4: pick model ----------
        console.print(f"\n[bold cyan]Step 4/4 — choose a model for [bold]{provider}[/bold][/bold cyan]")
        models: list[str] = []
        if key or provider in ("ollama",):
            console.print("  [dim]Fetching available models…[/dim]")
            try:
                models = list_models_for(provider, api_key=key or None, base_url=base_url)
            except Exception as exc:
                if isinstance(exc, ProviderError):
                    _friendly_error(exc)
                else:
                    console.print(f"  [yellow]Could not fetch model list: {exc}[/yellow]")
        if not models:
            models = list(KNOWN_MODELS.get(provider, []))

        if models:
            console.print(f"  [bold]{len(models)}[/bold] model(s) available:")
            for i, m in enumerate(models, 1):
                console.print(f"    [bold]{i:>2}[/bold]) [cyan]{m}[/cyan]")
            console.print("  Or type a model id manually.")
            model = _pick_numbered(console, "  Select model", models, allow_text=True)
        else:
            console.print("  [yellow]No model list available — type a model id.[/yellow]")
            model = _ask("  Model id")

        if model:
            cfg.set_model(provider, model)

        self._build_agent()

        # ---------- optional: auto-approve ----------
        if Confirm.ask("\n  [yellow]?[/yellow] Enable [bold]auto-approve[/bold] (skip permission prompts for file writes / shell)?", default=False, console=console):
            cfg.toggle_auto_approve(True)
            self.agent.config.auto_approve = True
            console.print("  [green]Auto-approve ON.[/green]")

        console.print(Panel(
            f"[bold green]Setup complete![/bold green]\n"
            f"  provider:  {provider}\n"
            f"  base_url:  {base_url or '(provider default)'}\n"
            f"  model:     {self.model_name}\n\n"
            f"Type anything below to start chatting, or /status to review.",
            border_style="green",
        ))

    def handle_command(self, line: str) -> bool:
        """Return False to exit, True to continue."""
        stripped = line.strip()
        if not stripped:
            return True
        if not stripped.startswith("/"):
            return None  # not a command, treat as agent input

        try:
            tokens = shlex.split(stripped)
        except ValueError as exc:
            console.print(f"[red]parse error:[/red] {exc}")
            return True

        cmd = tokens[0].lower()
        args = tokens[1:]

        if cmd in ("/exit", "/quit", "/q"):
            return False
        if cmd in ("/help", "/h", "/?"):
            self.show_help(); return True
        if cmd == "/setup":
            self.setup_wizard(); return True
        if cmd == "/connect":
            self.cmd_connect(args); return True
        if cmd == "/provider":
            self.cmd_provider(args); return True
        if cmd == "/model":
            self.cmd_model(args); return True
        if cmd in ("/models", "/list-models"):
            self.cmd_models(args); return True
        if cmd == "/plan":
            self.cmd_mode(Mode.PLAN); return True
        if cmd == "/build":
            self.cmd_mode(Mode.BUILD); return True
        if cmd == "/system":
            self.cmd_toggle(args, "system"); return True
        if cmd == "/approve":
            self.cmd_toggle(args, "approve"); return True
        if cmd == "/skills":
            self.show_skills(); return True
        if cmd == "/skill":
            self.cmd_skill(args); return True
        if cmd == "/session":
            self.cmd_session(args); return True
        if cmd == "/memory":
            self.cmd_memory(args); return True
        if cmd == "/verbose":
            self.cmd_verbose(args); return True
        if cmd == "/status":
            self.show_status(); return True
        if cmd == "/clear":
            self.agent.clear_history(); self._save_session()
            console.print("[dim]history cleared[/dim]"); return True
        if cmd == "/usage":
            console.print(self.agent.usage_report()); return True

        console.print(f"[red]unknown command:[/red] {cmd}. Type /help.")
        return True

    def run(self) -> None:
        print_banner()
        self.show_status()
        console.print()

        while True:
            try:
                line = read_line("[bold green]you[/bold green] ", console,
                                 history=self._input_history,
                                 on_ctrl_o=self._toggle_verbose)
            except (EOFError, KeyboardInterrupt):
                console.print("\n[dim]bye.[/dim]")
                return

            if line.strip():
                self._input_history.append(line.strip())

            verdict = self.handle_command(line)
            if verdict is False:
                console.print("[dim]bye.[/dim]")
                return
            if verdict is True:
                continue

            try:
                console.print()
                console.print("[bold magenta]agent[/bold magenta]")
                self.agent.run(line)
                console.print()
                console.print(f"[dim]{self.agent.usage_report()}[/dim]")
            except KeyboardInterrupt:
                console.print("\n[yellow]interrupted[/yellow]")
            except Exception as exc:
                _friendly_error(exc)
            finally:
                self._save_session()


@app.command()
def main(
    workdir: Optional[str] = typer.Option(
        None, "--workdir", "-d", help="Working directory for the agent (default: cwd)."
    ),
    provider: Optional[str] = typer.Option(
        None, "--provider", "-p", help="Override default provider for this run."
    ),
    model: Optional[str] = typer.Option(
        None, "--model", "-m", help="Override default model for this run."
    ),
    non_interactive: bool = typer.Option(
        False, "--prompt", help="Run a single non-interactive prompt then exit.", is_flag=True
    ),
    prompt_text: Optional[str] = typer.Option(
        None, "--text", help="Prompt text when --prompt is used."
    ),
    show_version: bool = typer.Option(
        False, "--version", help="Print version and exit.", is_flag=True
    ),
) -> None:
    """Start the ioscode REPL."""
    if show_version:
        console.print(f"ioscode {__version__}")
        raise typer.Exit()
    wd = os.path.abspath(workdir) if workdir else os.getcwd()

    cfg = ConfigStore()
    if provider:
        cfg.set_default_provider(provider.lower())
    if model:
        cfg.set_model(cfg.settings.default_provider, model)

    session = Session(workdir=wd)

    has_any_key = any(
        cfg.get_key(p) for p in set(cfg.settings.api_keys) | {"anthropic", "openai"}
    )
    interactive = bool(sys.stdin.isatty())
    if not has_any_key and interactive and not non_interactive:
        console.print("[dim]No provider configured yet — starting the setup wizard.[/dim]\n")
        session.setup_wizard()

    if non_interactive:
        text = prompt_text
        if text is None:
            text = Prompt.ask("[bold green]prompt[/bold green]")
        try:
            session.agent.run(text)
            console.print(f"\n[dim]{session.agent.usage_report()}[/dim]")
        except Exception as exc:
            _friendly_error(exc)
            raise typer.Exit(code=1)
        finally:
            session._save_session()
        return

    session.run()


def entrypoint() -> None:
    """Console-script entrypoint declared in setup.py."""
    app()


if __name__ == "__main__":
    entrypoint()