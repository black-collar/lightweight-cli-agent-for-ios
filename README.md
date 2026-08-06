# cli-agent

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies](https://img.shields.io/badge/deps-2%20pure--python%20packages-brightgreen)

**cli-agent** is a lightweight, self-contained agentic coding CLI that talks to **Anthropic**, **OpenAI**, or **any OpenAI-compatible endpoint** (OpenRouter, Ollama Cloud, Ollama, Together, Groq, DeepSeek, xAI, Mistral, or a fully custom URL). It runs an autonomous plan/build loop with real tool use — reading, writing, editing files, running shell commands, and installing packages — all from your terminal.

Its biggest strength: **zero binary dependencies**. Every API call uses the Python standard library (`urllib`), so it installs and runs **out of the box on iPhone/iPad via the iSH app** — no SDK wheels, no Rust compilation, no fuss.

---

## Table of contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
  - [Desktop (macOS / Linux / Windows)](#desktop)
  - [iPhone & iPad (iSH)](#iphone--ipad-ish)
- [Quick start](#quick-start)
- [Slash commands](#slash-commands)
- [Connecting providers](#connecting-providers)
- [Example session](#example-session)
- [Modes & permissions](#modes--permissions)
- [Built-in tools](#built-in-tools)
- [Skills system](#skills-system)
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
- **Plan / Build modes** — plan first (read-only), then build (full access).
- **Permission gating** — every write/exec action asks for approval, or `/approve on` to auto-accept.
- **Path sandbox** — file tools can never escape your working directory.
- **Skills system** — teach the agent reusable procedures it saves and re-loads later.
- **Persistent config** — provider, model, and keys survive restarts in `~/.cli-agent/config.json`.
- **Interactive setup wizard** — `/setup` walks you through provider → key → URL → model step by step.
- **Rich + Typer UI** — colored prompts, status panels, and live tool-call traces.
- **Runs on iOS/iPad** — pure-Python, no binary wheels required.

## Requirements

- **Python 3.10+**
- Only two pip packages: `rich` and `typer` (both pure Python)
- An API key for at least one supported provider (or a local Ollama server)

## Install

### Desktop

```bash
git clone https://github.com/black-collar/lightweight-cli-agent-for-ios.git
cd lightweight-cli-agent-for-ios
pip install -r requirements.txt
pip install -e .
```

This registers the `cli-agent` command. If your system blocks pip with
`externally-managed-environment`, add `--break-system-packages`.

### iPhone & iPad (iSH)

Install the [iSH app](https://apps.apple.com/app/ish-shell/id1435099001), open a shell, then:

```sh
apk add python3 py3-pip
git clone https://github.com/black-collar/lightweight-cli-agent-for-ios.git
cd lightweight-cli-agent-for-ios
pip install -r requirements.txt
pip install .
cli-agent
```

That's it — no binary wheels, so both the 32-bit and 64-bit iSH builds work.

## Quick start

```bash
cli-agent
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
| `/status` | Show provider, model, mode, access, keys, tokens |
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
$ cli-agent

you: /setup
     → pick 3 (openrouter), paste key, accept default URL, pick a model

you: make a python script that prints the fibonacci sequence to 20

agent:
  ▶ write_file("fib.py", "...")
  ✓ write_file → Wrote 210 chars to 'fib.py'.
  ▶ run_command("python fib.py")
  ✓ run_command → 0, 1, 1, 2, 3, 5, 8, 13, 21, 34 ... [exit code: 0]
Done. Saved as fib.py and verified it runs.
```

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
| `write_file` | write | Create or overwrite a file (creates parent dirs) |
| `edit_file` | write | Find-and-replace text |
| `run_command` | write | Run a shell command (120 s timeout) |
| `install_package` | write | `pip install` a package |
| `add_skill` | write | Save a reusable SKILL.md |

All file tools are **sandboxed** to the working directory — paths that escape it are rejected.

## Skills system

A *skill* is a `SKILL.md` file that packages reusable instructions. The agent can save one
with the `add_skill` tool and activate it later by emitting this exact line in its response:

```
ACTIVATE_SKILL: <skill_name>
```

Skills are stored in `~/.cli-agent/skills/<name>/SKILL.md` and surface in future sessions.

## Config & security

- Config (provider, model, keys, base URLs, toggles) lives in **`~/.cli-agent/config.json`**.
- The file is written with **`chmod 600`** (owner-only read/write).
- Keys can also come from environment variables and are **never** written to your project or git history.
- `.gitignore` excludes `~/.cli-agent/`, caches, and build artifacts so secrets stay local.

## Non-interactive mode

```bash
cli-agent --prompt --text "summarize README.md"
cli-agent -d /path/to/project --prompt --text "add tests for tools.py"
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
| `HTTP 403: requires a subscription` | that model needs a paid plan; pick another with `/models` + `/model` |
| `HTTP 429: session usage limit` | free-tier quota exhausted; wait for reset or upgrade |
| `HTTP 308` redirect errors | the client follows redirects automatically while preserving your key; make sure the base URL is a `/v1`-style endpoint |
| No output on iSH | grant the app network access in iOS Settings |
| Agent refuses to write | you're in `/plan` or `/system off` — switch with `/build` / `/system on` |

## Project layout

```
cli_agent/
  __init__.py     public API exports
  agent.py        agentic loop, PLAN/BUILD modes, permissions
  providers.py    pure-stdlib HTTP providers (OpenAI-compatible + Anthropic)
  tools.py        tool registry + 8 built-in tools
  skills.py       SKILL.md loader/manager
  config.py       ~/.cli-agent/config.json
  cli.py          Typer REPL, /setup wizard, slash commands
requirements.txt
setup.py
LICENSE
```

## License

[MIT](LICENSE) © 2026 midnightaaryan
