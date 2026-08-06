# cli-agent

A full-fledged **agentic CLI** that connects to **Anthropic**, **OpenAI**, or **any OpenAI-compatible endpoint** (OpenRouter, Ollama Cloud, Together, Groq, DeepSeek, custom), runs an autonomous plan/build loop with tool use, persists config, and lets you hot-swap provider/model mid-session.

## Features

- **Any OpenAI-compatible provider** — Anthropic, OpenAI, OpenRouter, Ollama, Ollama Cloud, Together, Groq, DeepSeek, or any custom endpoint. Add with `/connect`.
- **`/models`** — live-fetch the model list from any connected provider's `/v1/models` endpoint.
- **Plan mode** (read-only) and **Build mode** (read + write + exec).
- **System access toggle** — instantly gate all write/exec tools with `/system on|off`.
- **Permission prompts** for every mutating tool, or `/approve on` to auto-accept.
- **Skills system** — the agent can save reusable SKILL.md procedures and re-load them later via `ACTIVATE_SKILL: <name>`.
- **Persistent config** in `~/.cli-agent/config.json` (chmod 600). Keys survive across sessions.
- **Path sandbox** — every file tool is constrained to the working directory.
- **Rich + Typer** terminal UI with colored prompts, status panel, and tool-call traces.

## Install

```bash
cd "midnight cli agent"
pip install -r requirements.txt
pip install -e .
```

This installs the `cli-agent` console script.

> **Zero binary dependencies.** All API calls go through the Python standard
> library (`urllib`), so no SDK packages (`openai`, `anthropic`) are required.
> Only pure-Python `rich` + `typer` are used. This is what makes the agent run
> on 32-bit iSH / iPad out of the box.

### On iPhone/iPad (iSH app)

```sh
apk add python3 py3-pip
cd ~/midnight\ cli\ agent        # or wherever you copied the folder
pip install -r requirements.txt
pip install .
cli-agent
```

Then `/setup` (auto-starts on first run) and pick a provider. Local Ollama works too.
If `pip install .` complains about permissions, add `--break-system-packages`.

## Run

```bash
cli-agent                       # start the REPL in the current directory
cli-agent -d /path/to/project   # start in a different working directory
cli-agent -p openai -m gpt-4o   # override provider and model
```

### First-time setup

Run `cli-agent`. On first launch (nothing configured) it automatically starts an **interactive setup wizard** that walks you through every option one at a time:

```
Step 1/4 — choose your AI provider   → numbered list (anthropic, openai, openrouter,
                                       ollama, ollama-cloud, together, groq, deepseek,
                                       mistral, xai, or custom)
Step 2/4 — API key                  → masked input (press Enter to keep an existing key)
Step 3/4 — base URL                 → pre-filled with the provider's default URL
Step 4/4 — choose a model           → live list of models the provider offers, pick by number
  + optional auto-approve toggle
```

Re-run it any time inside the REPL with `/setup`.

You can also skip the wizard and configure manually:

```
/connect anthropic sk-ant-...your-key...
```

Or set `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` in your environment.

### Connecting custom providers

Any OpenAI-compatible provider works. Examples:

```
/connect openai sk-...
/connect openrouter sk-or-v1-... https://openrouter.ai/api/v1
/connect ollama http://localhost:11434/v1
/connect ollama-cloud sk-... https://api.ollama.com/v1
/connect together sk-... https://api.together.xyz/v1
/connect groq gsk-... https://api.groq.com/openai/v1
/connect deepseek sk-... https://api.deepseek.com/v1
/connect custom https://my-llm.example.com/v1
```

The agent will ask for `base_url` if you don't supply it. Env-var fallbacks are also recognized: `<PROVIDER>_API_KEY`, `<PROVIDER>_BASE_URL`, `<PROVIDER>_MODEL`.

Then list what the provider offers:

```
/models                # current provider
/models openrouter     # any other connected provider
```

The output is a numbered table; pick one and run `/model <id>` to switch.

### Slash commands

| Command | What it does |
|---|---|
| `/help` | Show all commands |
| `/setup` | Run the interactive step-by-step configuration wizard |
| `/connect <provider> <key> [base_url]` | Save an API key (and optional base URL for custom providers) |
| `/provider [name]` | Show or switch provider |
| `/model [name]` | Show or switch model for the current provider |
| `/models [provider]` | List models offered by a provider (live fetch or curated) |
| `/plan` | Read-only mode — agent can only read files |
| `/build` | Default mode — read + write + exec |
| `/system on\|off` | Enable/disable write/exec tools globally |
| `/approve on\|off` | Auto-accept or prompt for every mutating tool call |
| `/skills` | List installed skills |
| `/status` | Show provider, model, mode, system access, token usage |
| `/clear` | Reset conversation history |
| `/usage` | Print cumulative token usage |
| `/exit`, `/quit` | Leave the REPL |

Anything else you type is sent to the agent as a user message.

### Non-interactive mode

```bash
cli-agent --prompt --text "summarize README.md"
```

## Built-in tools

| Tool | Mode | Purpose |
|---|---|---|
| `read_file` | read | Read a text file |
| `list_directory` | read | List a directory |
| `search_files` | read | Regex search across files |
| `write_file` | write | Create or overwrite a file |
| `edit_file` | write | Find-and-replace text |
| `run_command` | write | Run a shell command (timeout 120 s) |
| `install_package` | write | `pip install` a package |
| `add_skill` | write | Save a SKILL.md for future sessions |

Write tools require `/system on` AND user approval (or `/approve on`).

## File layout

```
midnight cli agent/
  cli_agent/                ← Python package
    __init__.py
    agent.py                ← agentic loop, modes, permissions
    providers.py            ← OpenAI + Anthropic adapters
    tools.py                ← tool registry + 8 built-in tools
    skills.py               ← SKILL.md loader/manager
    config.py               ← ~/.cli-agent/config.json
    cli.py                  ← Typer REPL + slash commands
  requirements.txt
  setup.py
```

Config and skills live in:

```
~/.cli-agent/config.json
~/.cli-agent/skills/<name>/SKILL.md
```

## License

MIT.