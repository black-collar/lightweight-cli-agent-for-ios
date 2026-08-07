# ioscode

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies](https://img.shields.io/badge/deps-2%20pure--python%20packages-brightgreen)
![CI](https://github.com/black-collar/ioscode/actions/workflows/ci.yml/badge.svg)

**ioscode** is a lightweight, self-contained agentic coding CLI that talks to **Anthropic**, **OpenAI**, or **any OpenAI-compatible endpoint** (OpenRouter, Ollama Cloud, Ollama, Together, Groq, DeepSeek, xAI, Mistral, or a fully custom URL). It runs an autonomous plan/build loop with real tool use — reading, writing, editing files, running shell commands, installing packages, querying git, spawning sub-agents, installing skills, and resuming past conversations — all from your terminal.

Its biggest strength: **zero binary dependencies**. Every API call uses the Python standard library (`urllib`), so it installs and runs **out of the box on iPhone/iPad via the iSH app** — no SDK wheels, no Rust compilation, no fuss.

---

## Table of contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
  - [Desktop (macOS / Linux / Windows)](#desktop)
  - [iPhone & iPad (iSH)](#iphone--ipad-ish)
- [Uninstall](#uninstall)
- [Quick start](#quick-start)
- [Slash commands](#slash-commands)
- [Connecting providers](#connecting-providers)
- [Example session](#example-session)
- [Modes & permissions](#modes--permissions)
- [Built-in tools](#built-in-tools)
- [Codebase search](#codebase-search)
- [Sub-agents](#sub-agents)
- [Long-term memory](#long-term-memory)
- [Conversation sessions](#conversation-sessions)
- [Skills system](#skills-system)
- [Collapsing tool activity](#collapsing-tool-activity)
- [Config & security](#config--security)
- [Non-interactive mode](#non-interactive-mode)
- [What to keep in mind](#what-to-keep-in-mind)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [License](#license)

---

## Features

- **Any provider** — Anthropic, OpenAI, or any OpenAI-compatible endpoint. Switch mid-session.
- **Live model listing** — `/models` queries a provider's API for its available models.
- **Local codebase index** — a pure-Python BM25 index over your repo gives the agent fast, ranked file search and auto-injects relevant snippets into context.
- **Git awareness** — inspect status/diff and stage + commit with permission-gated tools.
- **Sub-agent delegation** — spawn nested read-only agents to research tasks and report back.
- **Parallel tool calls** — independent read-only tools run in threads in the same turn.
- **Long-term memory** — past turns persist to disk and are recalled in future sessions.
- **Plan / Build modes** — plan first (read-only), then build (full access).
- **Permission gating** — every write/exec action asks for approval, or `/approve on` to auto-accept.
- **Path sandbox** — file tools can never escape your working directory.
- **Skills system** — teach the agent reusable procedures it saves and re-loads later; install skills from opencode / Claude / OpenAI-compatible ecosystems.
- **Conversation sessions** — every turn is saved; `/session resume` picks up a past conversation where it left off.
- **Collapsible tool activity** — tool calls show as one dim line by default; press `Ctrl+O` (or `/verbose on`) to expand full details.
- **Persistent config** — provider, model, and keys survive restarts in `~/.ioscode/config.json`.
- **Interactive setup wizard** — `/setup` walks you through provider → key → URL → model step by step.
- **Colored ASCII wordmark** — `ioscode` renders a figlet-style banner on launch.
- **Runs on iOS/iPad** — pure-Python, no binary wheels required.

## Requirements

- **Python 3.10+**
- Only two pip packages: `rich` and `typer` (both pure Python)
- An API key for at least one supported provider (or a local Ollama server)

## Install

### Desktop

```bash
git clone https://github.com/black-collar/ioscode.git
cd ioscode
pip install -r requirements.txt
pip install -e .
```

This registers the `ioscode` command. If your system blocks pip with
`externally-managed-environment`, add `--break-system-packages`.

### iPhone & iPad (iSH)

Install the [iSH app](https://apps.apple.com/app/ish-shell/id1435099001), open a shell, then:

```sh
# 1) First-time iSH setup — some iSH builds ship with broken/empty
#    package repositories, so pip is missing. Reset them and install:
rm -rf /ish

cat >/etc/apk/repositories <<EOF
https://dl-cdn.alpinelinux.org/alpine/v3.23/main
https://dl-cdn.alpinelinux.org/alpine/v3.23/community
EOF

apk update
apk upgrade -U
apk add python3 py3-pip git
python3 --version

# 2) Get the code
git clone https://github.com/black-collar/ioscode.git
cd ioscode

# 3) Install (Alpine's pip blocks system-wide installs — this bypasses that)
pip install . --break-system-packages

# 4) Run it
ioscode
```

That's it — no binary wheels, so both the 32-bit and 64-bit iSH builds work.

## Uninstall

To completely remove ioscode (the binary **and** every local file it created):

**1. Uninstall the package**

```sh
pip uninstall ioscode
```

If pip refuses (externally-managed environment / PEP 668), add `--break-system-packages`:

```sh
pip uninstall ioscode --break-system-packages
```

The `ioscode` command lives at `~/.local/bin/ioscode` (or `/usr/local/bin` on some iSH
setups) and is removed by this step. If it lingers, delete it manually:
`rm -f "$(which ioscode)"`.

**2. Delete user data** (config + API keys, sessions, skills, memory)

```sh
rm -rf ~/.ioscode ~/.cli-agent
```

This erases your saved API keys (`config.json`), conversation sessions, installed skills,
and long-term memory — the part a plain `pip uninstall` does **not** touch.

**3. (Optional) remove the source checkout** if you installed from a repo copy

```sh
rm -rf <path-to-repo>
```

Note: Python itself is left untouched — this only removes ioscode.

## Quick start

```bash
ioscode
```

On the first run with nothing configured, the **setup wizard starts automatically**:

```
Step 1/4 — choose your AI provider   → numbered list (11 providers incl. custom)
Step 2/4 — API key                  → masked input
Step 3/4 — base URL                 → pre-filled with the provider's default
Step 4/4 — choose a model           → live list from the provider, pick by number
  + optional auto-approve toggle
```

Then just type tasks:

```
you: create a folder called myproject and build a Flask todo app inside it
```

## Slash commands

| Command | What it does |
|---|---|
| `/help` | Show help |
| `/setup` | Run the interactive configuration wizard |
| `/connect <provider> <key> [base_url]` | Save an API key (and optional base URL) |
| `/provider [name]` | Show or switch provider |
| `/model [name]` | Show or switch model for the current provider |
| `/models [provider]` | List models a provider offers (live fetch) |
| `/plan` | Read-only mode — agent can only read/search |
| `/build` | Full mode — read + write + exec (default) |
| `/system on\|off` | Enable/disable write + exec tools globally |
| `/approve on\|off` | Auto-accept tool permission prompts |
| `/skills` | List installed skills |
| `/skill` | Manage skills: `/skill list`, `/skill install <path-or-url>`, `/skill show <name>`, `/skill remove <name>`, `/skill dir` |
| `/session` | Manage conversations: `/session list`, `/session new`, `/session resume <n>`, `/session delete <n>` (n = number from list, or paste the id) |
| `/memory` | Show / search (`/memory search <q>`) / clear (`/memory clear`) long-term memory |
| `/verbose [on\|off]` | Expand/collapse tool activity (same as `Ctrl+O`) |
| `/status` | Show provider, model, mode, access, keys, tokens, index, memory, session |
| `/clear` | Reset conversation history |
| `/usage` | Print cumulative token usage |
| `/exit` / `/quit` | Leave the REPL |

**Aliases:** `/h` `/?` = help · `/list-models` = models · `/q` = exit

Anything else you type is sent to the agent as a user message.

## Connecting providers

Any OpenAI-compatible provider works. The wizard handles it, or connect manually:

```
/connect anthropic sk-ant-...
/connect openai sk-...
/connect openrouter sk-or-v1-... https://openrouter.ai/api/v1
/connect ollama http://localhost:11434/v1          # local, key can be blank
/connect ollama-cloud sk-... https://api.ollama.com/v1
/connect together sk-... https://api.together.xyz/v1
/connect groq gsk-... https://api.groq.com/openai/v1
/connect deepseek sk-... https://api.deepseek.com/v1
/connect custom https://my-llm.example.com/v1
```

Environment-variable fallbacks are also recognized per provider:
`<PROVIDER>_API_KEY`, `<PROVIDER>_BASE_URL`, `<PROVIDER>_MODEL`.

List what a provider offers, then switch to one:

```
/models
/models openrouter
/model anthropic/claude-sonnet-4
```

## Example session

```
$ ioscode

  _                         _
 (_) ___  ___  ___ ___   __| | ___
 | |/ _ \/ __|/ __/ _ \ / _` |/ _ \
 | | (_) \__ \ (_| (_) | (_| |  __/
 |_|\___/|___/\___\___/ \__,_|\___|

you: /setup
     → pick 3 (openrouter), paste key, accept default URL, pick a model

you: make a python script that prints the fibonacci sequence to 20

agent:
  ⚙ write_file fib.py ✓
  ⚙ run_command python fib.py ✓
  ⚙ read_file fib.py ✓
Done. Saved as fib.py and verified it runs (0, 1, 1, 2, 3, 5, 8, ...).
```

Tool calls are collapsed to one dim line each. Press **Ctrl+O** at any prompt to expand
them into full `▶ name(args)` / `✓ name → result` detail, or `/verbose on`.

## Modes & permissions

| Mode | Read tools | Write/exec tools |
|---|---|---|
| `/plan` | ✅ | ❌ (never) |
| `/build` | ✅ | ✅ (with permission) |

- In `/plan`, the agent may only explore — it cannot modify anything.
- In `/build`, every mutating action asks **Y/N** first unless `/approve on`.
- `/system off` disables all write/exec tools regardless of mode — a global kill-switch.

## Built-in tools

| Tool | Kind | Purpose |
|---|---|---|
| `read_file` | read | Read a text file |
| `list_directory` | read | List a directory |
| `search_files` | read | Regex search across files |
| `search_index` | read | Ranked BM25 search across the whole repo |
| `spawn_subagent` | read | Delegate a read-only task to a nested sub-agent |
| `git_status` | read | Show branch, status, diff stats |
| `git_diff` | read | Show the working-tree diff |
| `git_commit` | write | Stage changed files and commit |
| `write_file` | write | Create or overwrite a file (creates parent dirs) |
| `edit_file` | write | Find-and-replace text |
| `run_command` | write | Run a shell command (120 s timeout) |
| `install_package` | write | `pip install` a package |
| `add_skill` | write | Save a reusable SKILL.md |

All file tools are **sandboxed** to the working directory — paths that escape it are rejected.

## Codebase search

On the first task, ioscode builds a lightweight **BM25 inverted index** of your working
directory in pure Python (no embeddings, no binaries). It then:

1. Auto-injects the top-matching file snippets into context so it finds relevant code
   without reading every file — which keeps large repos inside the context window.
2. Exposes the `search_index` tool so the agent can run ranked queries on demand.

Binary files, caches, `.git`, virtualenvs, and `.ioscode/` are skipped automatically.

## Sub-agents

The `spawn_subagent` tool lets the main agent delegate a self-contained research or planning
task to a **nested, read-only agent** (max nesting depth 2) and receive its report. Sub-agents
can explore and search but can never modify anything.

## Long-term memory

Every completed turn is saved to `~/.ioscode/memory/memory.jsonl`. On later turns, the BM25
scorer recalls the most relevant past sessions and injects them into context, so a new session
remembers what you built before. Manage it with `/memory`:

```
/memory               → show recent saved turns
/memory search <q>    → find matching past sessions
/memory clear         → wipe memory
```

## Conversation sessions

Sessions take memory one step further: they capture the **full conversation** (not just
one-line summaries). Each turn is saved to `~/.ioscode/sessions/<id>.json` automatically,
so you can quit, come back later, and pick up exactly where you left off.

```
/session              → list saved sessions (current one marked ← current)
/session new          → start a fresh conversation
/session resume       → pick a session from an interactive numbered menu
/session resume <n>   → resume by number shown in /session list
/session delete <n>   → remove a session by number (or paste its id)
```

`/status` shows the active session id. Session files keep the most recent 80 messages, so
resuming stays light even after long chats. Numbers always refer to the ordering printed by
`/session list` (most recently updated first); the full id is accepted anywhere a number is.

## Skills system

A *skill* is a `SKILL.md` file that packages reusable instructions. The agent can save one
with the `add_skill` tool and activate it later by emitting this exact line in its response:

```
ACTIVATE_SKILL: <skill_name>
```

Skills are stored in `~/.ioscode/skills/<name>/SKILL.md` and surface in future sessions.

**Installing skills from other agents.** ioscode uses the same `SKILL.md` format (a YAML
front-matter block with `name` and `description`, plus markdown instructions) as **opencode**,
**Anthropic Claude Code**, and **OpenAI agent skills** — so those skills install directly:

```
/skill install ~/.agents/skills/caveman              # local opencode skill dir
/skill install ./my-skill/SKILL.md                   # local SKILL.md file
/skill install https://raw.githubusercontent.com/<org>/<repo>/main/skills/<name>/SKILL.md
/skill show <name>          # preview instructions
/skill remove <name>        # uninstall
/skill dir                  # where skills live
```

## Collapsing tool activity

By default every tool call prints a **single dim line** (`⚙ write_file fib.py ✓`) so the chat
stays clean. If you want to watch the full detail — arguments, results, streamed errors — press
**Ctrl+O** while typing at any prompt, or run `/verbose on`:

| State | Tool output |
|---|---|
| collapsed (default) | `⚙ write_file fib.py ✓` |
| expanded (`Ctrl+O` / `/verbose on`) | `▶ write_file("fib.py", "...")` then `✓ write_file → Wrote 210 chars…` |

The toggle applies instantly and lasts for the rest of the session.

## Config & security

- Config (provider, model, keys, base URLs, toggles) lives in **`~/.ioscode/config.json`**
  (auto-migrated from the legacy `~/.cli-agent/` location on first run).
- The file is written with **`chmod 600`** (owner-only read/write).
- Keys can also come from environment variables and are **never** written to your project or git history.
- `.gitignore` excludes `~/.ioscode/`, caches, and build artifacts so secrets stay local.
- `git_commit` auto-stages changes **except** secrets and caches (`.env`, keys, `.ioscode/`,
  `__pycache__/`, `node_modules/`, …).

## Non-interactive mode

```bash
ioscode --prompt --text "summarize README.md"
ioscode -d /path/to/project --prompt --text "add tests for tools.py"
```

Run a single task and exit — useful for scripts and shortcuts.

## What to keep in mind

- **Quota matters.** Cloud providers have free tiers with per-session limits (e.g. Ollama Cloud's 429 "session usage limit") and some models require subscriptions. Check your provider's plan.
- **The agent executes real commands.** It can run any shell command and write files. Only grant it access to directories you trust, and keep `/system off` or watch the Y/N prompts if unsure.
- **iSH specifics.** Use `--break-system-packages` if pip refuses on Alpine. If you can't reach the internet in iSH, enable your network permission for the app.
- **Tool results are truncated** (50 KB) to keep context small; huge files may be summarized partially.
- **Max 25 iterations** per turn — long tasks may be cut off with a notice; re-prompt to continue.

## Troubleshooting

| Problem | Fix |
|---|---|
| `pip install` blocked (externally-managed) | add `--break-system-packages` or use a venv (`python3 -m venv .venv`) |
| `pip` missing on iSH / "no module named pip" | run the first-time iSH setup in the [install section](#iphone--ipad-ish) (reset `/etc/apk/repositories`, `apk update`, `apk add python3 py3-pip`) |
| `HTTP 403: requires a subscription` | that model needs a paid plan; pick another with `/models` + `/model` |
| `HTTP 429: session usage limit` | free-tier quota exhausted; wait for reset or upgrade |
| `HTTP 308` redirect errors | the client follows redirects automatically while preserving your key; make sure the base URL is a `/v1`-style endpoint |
| No output on iSH | grant the app network access in iOS Settings |
| Agent refuses to write | you're in `/plan` or `/system off` — switch with `/build` / `/system on` |

## Project layout

```
ioscode/
  __init__.py     public API exports, version
  agent.py        agentic loop, PLAN/BUILD modes, sub-agents, parallel tools
  providers.py    pure-stdlib HTTP providers (OpenAI-compatible + Anthropic)
  tools.py        tool registry + 13 built-in tools (incl. git, index, subagent)
  index.py        BM25 codebase index (pure Python)
  memory.py       long-term memory store (~/.ioscode/memory/)
  session.py      conversation sessions (~/.ioscode/sessions/)
  ui.py           raw-mode line editor (Ctrl+O, arrows, history)
  skills.py       SKILL.md loader/manager + installer
  config.py       ~/.ioscode/config.json
  cli.py          Typer REPL, ASCII banner, /setup wizard, slash commands
tests/
  test_smoke.py   offline mock-server tests (providers + agent loop)
  test_features.py tests for index, memory, git tools, sub-agents, parallelism
  test_session.py tests for session persistence + skill installation
requirements.txt
setup.py
LICENSE
```

## License

[MIT](LICENSE) © 2026 midnightaaryan
