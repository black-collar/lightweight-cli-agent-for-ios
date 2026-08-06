"""
ioscode - a lightweight agentic coding CLI that supports
OpenAI-type *and* Anthropic providers, plan / build modes,
a pluggable skills system, and system-level task execution.
"""

from .agent import Agent, AgentConfig, Mode
from .providers import LLMResponse, ToolCall, get_provider, list_models_for
from .tools import Tool, ToolRegistry, default_tools
from .skills import SkillManager
from .config import ConfigStore, AgentSettings, KNOWN_MODELS
from .index import BM25, CodeIndex, build_index
from .memory import MemoryStore

__all__ = [
    "Agent", "AgentConfig", "Mode",
    "LLMResponse", "ToolCall", "get_provider", "list_models_for",
    "Tool", "ToolRegistry", "default_tools",
    "SkillManager",
    "ConfigStore", "AgentSettings", "KNOWN_MODELS",
    "BM25", "CodeIndex", "build_index",
    "MemoryStore",
]

__version__ = "2.0.1"
