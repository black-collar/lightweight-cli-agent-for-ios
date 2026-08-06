"""
cli-agent package - a full-fledged agentic CLI that supports
OpenAI-type *and* Anthropic providers, plan / build modes,
a pluggable skills system, and system-level task execution.
"""

from .agent import Agent, AgentConfig, Mode
from .providers import LLMResponse, ToolCall, get_provider, list_models_for
from .tools import Tool, ToolRegistry, default_tools
from .skills import SkillManager
from .config import ConfigStore, AgentSettings, KNOWN_MODELS

__all__ = [
    "Agent", "AgentConfig", "Mode",
    "LLMResponse", "ToolCall", "get_provider", "list_models_for",
    "Tool", "ToolRegistry", "default_tools",
    "SkillManager",
    "ConfigStore", "AgentSettings", "KNOWN_MODELS",
]

__version__ = "1.5.0"
