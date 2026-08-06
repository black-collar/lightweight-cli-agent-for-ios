"""
Smoke tests for cli-agent using a local mock HTTP server - no network,
no real API keys, no third-party test deps.

Run:  python -m unittest discover -s tests
"""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cli_agent.agent import Agent, AgentConfig
from cli_agent.providers import HttpAnthropicProvider, HttpOpenAIProvider, get_provider

MODELS = ["mock-model-v1", "mock-model-v2"]


def _read_json(handler):
    length = int(handler.headers.get("content-length", "0"))
    return json.loads(handler.rfile.read(length)) if length else {}


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, payload, code=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._send({"data": [{"id": m} for m in MODELS]})
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self):
        if self.path.rstrip("/").endswith("/messages"):
            self._send({
                "content": [{"type": "text", "text": "anthropic mock reply"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 5, "output_tokens": 7},
            })
            return
        if self.path.rstrip("/").endswith("/chat/completions"):
            body = _read_json(self)
            last = body.get("messages", [])[-1]
            if last.get("role") == "tool":
                self._send({
                    "choices": [{"message": {"role": "assistant",
                                             "content": "done: file written"},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                })
                return
            self._send({
                "choices": [{"message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "write_file",
                                     "arguments": json.dumps(
                                         {"path": "hello.txt", "content": "hello world"})},
                    }],
                }, "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 6},
            })
            return
        self._send({"error": "not found"}, 404)


class SmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.port = server.server_address[1]
        cls.thread = threading.Thread(target=server.serve_forever, daemon=True)
        cls.thread.start()
        cls.server = server

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def test_imports(self):
        import cli_agent
        self.assertTrue(cli_agent.__version__)

    def test_get_provider(self):
        self.assertIsInstance(get_provider("anthropic", api_key="test"), HttpAnthropicProvider)
        p = get_provider("openrouter", api_key="test", base_url=self.base_url)
        self.assertIsInstance(p, HttpOpenAIProvider)
        self.assertEqual(p.name, "openrouter")

    def test_list_models(self):
        p = HttpOpenAIProvider(api_key="test", model="x", base_url=self.base_url)
        self.assertEqual(p.list_models(), MODELS)

    def test_openai_chat_and_tool_loop(self):
        with tempfile.TemporaryDirectory() as workdir:
            provider = HttpOpenAIProvider(api_key="test", model="mock-model-v1",
                                          base_url=self.base_url)
            agent = Agent(config=AgentConfig(auto_approve=True),
                          workdir=workdir, provider=provider)
            events = []
            agent.on_tool_start = lambda name, args: events.append(("start", name))
            agent.on_tool_end = lambda name, result: events.append(("end", name))
            result = agent.run("write a greeting file")
            self.assertIn("done", result)
            self.assertEqual(events, [("start", "write_file"), ("end", "write_file")])
            with open(os.path.join(workdir, "hello.txt")) as fh:
                self.assertEqual(fh.read(), "hello world")
            self.assertGreater(agent.total_usage["input"] + agent.total_usage["output"], 0)

    def test_anthropic_chat(self):
        provider = HttpAnthropicProvider(api_key="test", model="claude-x",
                                         base_url=self.base_url)
        resp = provider.chat(messages=[{"role": "user", "content": "hi"}],
                             system="sys", tools=[])
        self.assertEqual(resp.text, "anthropic mock reply")
        self.assertEqual(resp.usage, {"input": 5, "output": 7})


if __name__ == "__main__":
    unittest.main()
