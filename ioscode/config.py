"""
config.py
=========
Persistent configuration + credential management.
Stores provider/model preferences and API keys in
~/.ioscode/config.json so /provider, /model, and /connect survive
across sessions without hand-editing .env files.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Optional

CONFIG_DIR = Path.home() / ".ioscode"
CONFIG_PATH = CONFIG_DIR / "config.json"
LEGACY_CONFIG_PATH = Path.home() / ".cli-agent" / "config.json"


def _migrate_legacy_config() -> None:
    """Copy config from the old ~/.cli-agent dir if the new one is missing."""
    try:
        if CONFIG_PATH.is_file() or not LEGACY_CONFIG_PATH.is_file():
            return
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(LEGACY_CONFIG_PATH.read_text(encoding="utf-8"))
    except OSError:
        pass

KNOWN_MODELS = {
    "anthropic": [
        "claude-opus-4-1-20250805",
        "claude-sonnet-4-20250514",
        "claude-3-7-sonnet-20250219",
        "claude-3-5-haiku-20241022",
    ],
    "openai": [
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4.1",
        "o3",
        "o3-mini",
    ],
}


@dataclass
class AgentSettings:
    default_provider: str = "anthropic"
    default_model: Dict[str, str] = field(default_factory=lambda: {
        "anthropic": "claude-sonnet-4-20250514",
        "openai": "gpt-4o",
    })
    api_keys: Dict[str, str] = field(default_factory=dict)
    base_urls: Dict[str, str] = field(default_factory=dict)
    system_access: bool = True
    auto_approve: bool = False


class ConfigStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        if path is None:
            _migrate_legacy_config()
        self.path = path or CONFIG_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.settings = self._load()

    def _load(self) -> AgentSettings:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                s = AgentSettings()
                s.default_provider = data.get("default_provider", s.default_provider)
                s.default_model.update(data.get("default_model", {}))
                s.api_keys.update(data.get("api_keys", {}))
                s.base_urls.update(data.get("base_urls", {}))
                s.system_access = data.get("system_access", s.system_access)
                s.auto_approve = data.get("auto_approve", s.auto_approve)
                return s
            except Exception:
                pass
        return AgentSettings()

    def save(self) -> None:
        self.path.write_text(json.dumps(asdict(self.settings), indent=2), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except Exception:
            pass

    def set_key(self, provider: str, api_key: str, base_url: Optional[str] = None) -> None:
        self.settings.api_keys[provider] = api_key
        if base_url:
            self.settings.base_urls[provider] = base_url
        self.save()

    def get_key(self, provider: str) -> Optional[str]:
        if provider in self.settings.api_keys:
            return self.settings.api_keys[provider]
        env_var = ("ANTHROPIC_API_KEY" if provider == "anthropic"
                   else f"{provider.upper().replace('-', '_')}_API_KEY")
        return os.getenv(env_var)

    def get_base_url(self, provider: str) -> Optional[str]:
        if provider in self.settings.base_urls:
            return self.settings.base_urls[provider]
        env_var = f"{provider.upper().replace('-', '_')}_BASE_URL"
        return os.getenv(env_var) or (
            os.getenv("OPENAI_BASE_URL") if provider == "openai" else None
        )

    def set_model(self, provider: str, model: str) -> None:
        self.settings.default_model[provider] = model
        self.save()

    def get_model(self, provider: str) -> str:
        return self.settings.default_model.get(provider, KNOWN_MODELS.get(provider, [""])[0])

    def set_default_provider(self, provider: str) -> None:
        self.settings.default_provider = provider
        self.save()

    def toggle_system_access(self, enabled: bool) -> None:
        self.settings.system_access = enabled
        self.save()

    def toggle_auto_approve(self, enabled: bool) -> None:
        self.settings.auto_approve = enabled
        self.save()

    def redacted_status(self) -> Dict[str, str]:
        out = {}
        providers = set(self.settings.api_keys) | {"anthropic", "openai"}
        for p in sorted(providers):
            key = self.get_key(p)
            out[p] = (f"connected ({key[:6]}...{key[-4:]})" if key and len(key) > 10
                      else ("connected" if key else "not connected"))
        return out
