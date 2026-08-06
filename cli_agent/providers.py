"""
providers.py
============
Unified LLM-provider abstraction supporting both OpenAI-type and
Anthropic-type API keys, so the agentic loop in agent.py never has
to know which provider it's talking to.
"""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    usage: Dict[str, int] = field(default_factory=dict)

    @property
    def wants_tool(self) -> bool:
        return self.stop_reason == "tool_use" and bool(self.tool_calls)


class LLMProvider(ABC):
    name: str = "base"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url

    @abstractmethod
    def chat(self, messages, system, tools, max_tokens=4096) -> LLMResponse: ...

    @abstractmethod
    def make_tool_result_message(self, tool_call_id: str, content: str) -> Dict[str, Any]: ...

    @abstractmethod
    def make_assistant_message(self, response: LLMResponse) -> Dict[str, Any]: ...

    @abstractmethod
    def list_models(self) -> List[str]: ...

    @staticmethod
    def _truncate(text: str, limit: int = 50_000) -> str:
        if len(text) <= limit:
            return text
        return text[:limit] + f"\n\n... [truncated, {len(text) - limit} chars omitted]"


class _HttpMixin:
    """Raw urllib HTTP client - no SDK, no binary wheels, works anywhere
    (including 32-bit iSH on iPad)."""

    _user_agent = "cli-agent/1.5.0"
    _timeout = 180

    def _request(self, method: str, url: str, headers: Dict[str, str],
                 body: Optional[str] = None) -> Any:
        import urllib.error
        import urllib.request
        from urllib.parse import urljoin

        redirects = 0
        while True:
            req = urllib.request.Request(url, method=method)
            for k, v in headers.items():
                req.add_header(k, v)
            if body is not None:
                req.data = body.encode("utf-8")
            try:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    raw = resp.read()
                break
            except urllib.error.HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308) and exc.headers.get("location"):
                    redirects += 1
                    if redirects > 5:
                        raise RuntimeError(f"Too many redirects from {url}")
                    # follow the redirect ourselves so Authorization survives
                    # cross-host hops (urllib drops it for security)
                    target = urljoin(url, exc.headers["location"])
                    exc.close()
                    url = target
                    continue
                detail = exc.read().decode("utf-8", "replace")[:800]
                raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}")
            except Exception as exc:
                raise RuntimeError(f"Request to {url} failed: {exc}")
        text = raw.decode("utf-8", "replace")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    def _endpoint(self, path: str) -> str:
        base = (self.base_url or "").rstrip("/")
        if not base:
            base = self._default_base_url
        return base + path


class HttpOpenAIProvider(_HttpMixin, LLMProvider):
    """OpenAI-compatible provider over plain HTTP (works for openai, openrouter,
    ollama, together, groq, deepseek, and any custom endpoint)."""
    name = "openai"
    _default_base_url = "https://api.openai.com/v1"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None,
                 name: Optional[str] = None):
        super().__init__(api_key=api_key, model=model,
                         base_url=base_url or self._default_base_url)
        if name:
            self.name = name

    def _headers(self) -> Dict[str, str]:
        h = {"content-type": "application/json", "user-agent": self._user_agent}
        if self.api_key and self.api_key != "local":
            h["authorization"] = f"Bearer {self.api_key}"
        return h

    def chat(self, messages, system, tools, max_tokens=4096) -> LLMResponse:
        url = self._endpoint("/chat/completions")
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = [
                {"type": "function", "function": {
                    "name": t["name"], "description": t["description"],
                    "parameters": t["input_schema"],
                }} for t in tools
            ]
            payload["tool_choice"] = "auto"

        data = self._request("POST", url, self._headers(), json.dumps(payload))

        if isinstance(data, str):
            raise RuntimeError(f"Unexpected response from {url}: {data[:300]}")
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"No choices in response from {url}: {str(data)[:300]}")
        msg = choices[0].get("message", {})

        tool_calls: List[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_raw": fn.get("arguments")}
            tool_calls.append(ToolCall(id=tc.get("id", ""), name=fn.get("name", ""),
                                       arguments=args))

        finish = choices[0].get("finish_reason") or "stop"
        stop_reason = "tool_use" if finish in ("tool_calls", "function_call") else "end_turn"
        usage = data.get("usage") or {}
        return LLMResponse(
            text=msg.get("content") or "",
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage={"input": usage.get("prompt_tokens", 0),
                   "output": usage.get("completion_tokens", 0)},
        )

    def make_tool_result_message(self, tool_call_id: str, content: str) -> Dict[str, Any]:
        return {"role": "tool", "tool_call_id": tool_call_id, "content": self._truncate(content)}

    def make_assistant_message(self, response: LLMResponse) -> Dict[str, Any]:
        msg: Dict[str, Any] = {"role": "assistant", "content": response.text}
        if response.tool_calls:
            msg["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}}
                for tc in response.tool_calls
            ]
            if not response.text:
                msg["content"] = None
        return msg

    def list_models(self) -> List[str]:
        url = self._endpoint("/models")
        data = self._request("GET", url, self._headers())
        if isinstance(data, str):
            raise RuntimeError(f"Unexpected response from {url}: {data[:300]}")
        return sorted({m.get("id") for m in (data.get("data") or []) if m.get("id")})


class HttpAnthropicProvider(_HttpMixin, LLMProvider):
    """Anthropic provider over plain HTTP (no SDK required)."""
    name = "anthropic"
    _default_base_url = "https://api.anthropic.com"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        super().__init__(api_key=api_key, model=model,
                         base_url=base_url or self._default_base_url)
        self._api_path = "/v1/messages" if not self.base_url.rstrip("/").endswith("/v1") else "/messages"

    def _headers(self) -> Dict[str, str]:
        return {
            "content-type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "user-agent": self._user_agent,
        }

    def chat(self, messages, system, tools, max_tokens=4096) -> LLMResponse:
        url = self.base_url.rstrip("/") + self._api_path
        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
        }
        if tools:
            payload["tools"] = tools

        data = self._request("POST", url, self._headers(), json.dumps(payload))

        if isinstance(data, str):
            raise RuntimeError(f"Unexpected response from {url}: {data[:300]}")

        text_parts: List[str] = []
        tool_calls: List[ToolCall] = []
        for block in data.get("content") or []:
            btype = block.get("type")
            if btype == "text":
                text_parts.append(block.get("text", ""))
            elif btype == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.get("id", ""),
                    name=block.get("name", ""),
                    arguments=block.get("input") or {},
                ))

        usage = data.get("usage") or {}
        return LLMResponse(
            text="\n".join(text_parts),
            tool_calls=tool_calls,
            stop_reason="tool_use" if data.get("stop_reason") == "tool_use" else "end_turn",
            usage={"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)},
        )

    def make_tool_result_message(self, tool_call_id: str, content: str) -> Dict[str, Any]:
        return {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_call_id, "content": self._truncate(content)}
        ]}

    def make_assistant_message(self, response: LLMResponse) -> Dict[str, Any]:
        content: List[Dict[str, Any]] = []
        if response.text:
            content.append({"type": "text", "text": response.text})
        for tc in response.tool_calls:
            content.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments})
        return {"role": "assistant", "content": content}

    def list_models(self) -> List[str]:
        from .config import KNOWN_MODELS
        return list(KNOWN_MODELS.get("anthropic", []))


def get_provider(provider: str = "anthropic", model: Optional[str] = None,
                  base_url: Optional[str] = None, api_key: Optional[str] = None) -> LLMProvider:
    p = provider.lower().strip()
    if p == "anthropic":
        return HttpAnthropicProvider(
            api_key=api_key or os.getenv("ANTHROPIC_API_KEY", ""),
            model=model or os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
            base_url=base_url or os.getenv("ANTHROPIC_BASE_URL"),
        )
    # Anything else is treated as an OpenAI-compatible endpoint
    # (openai, openrouter, ollama, ollama-cloud, together, groq, deepseek, custom, …).
    env_key = f"{p.upper().replace('-', '_')}_API_KEY"
    env_base = f"{p.upper().replace('-', '_')}_BASE_URL"
    env_model = f"{p.upper().replace('-', '_')}_MODEL"
    resolved_key = api_key or os.getenv(env_key) or os.getenv("OPENAI_API_KEY", "")
    resolved_base = base_url or os.getenv(env_base) or os.getenv("OPENAI_BASE_URL")
    if not resolved_key and resolved_base:
        resolved_key = "local"
    return HttpOpenAIProvider(
        api_key=resolved_key,
        model=model or os.getenv(env_model) or os.getenv("OPENAI_MODEL", "gpt-4o"),
        base_url=resolved_base,
        name=p,
    )


def list_models_for(provider: str, api_key: Optional[str] = None,
                     base_url: Optional[str] = None) -> List[str]:
    """Build a provider and ask it for its model list."""
    p = get_provider(provider=provider, api_key=api_key, base_url=base_url)
    return p.list_models()
