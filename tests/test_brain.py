import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jarvis.brain import Brain, BrainError


@pytest.fixture
def server():
    """A small stand-in for an OpenAI-compatible API. The model name picks the behaviour."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            seen.append(body)
            if body["model"] == "slow":
                time.sleep(1.5)
            code = {"limited": 429, "badkey": 401, "gone": 404, "busy": 503}.get(body["model"], 200)
            if body["model"] == "picky" and any(x["role"] == "tool" for x in body["messages"]):
                code = 400
            if code != 200:
                self.send_response(code)
                self.end_headers()
                self.wfile.write(b'{"error":{"message":"no"}}')
                return
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            m, asked = body["model"], any(x["role"] == "tool" for x in body["messages"])
            if m in ("tooler", "picky") and not asked and "already run" not in body["messages"][-1]["content"]:
                for i, piece in enumerate([("a", "open_app", '{"na'), (None, None, 'me": "x"}'), ("b", "get_battery", "{}")]):
                    d = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [
                        {"index": 0, "finish_reason": None, "delta": {"tool_calls": [{"index": 0, "id": piece[0],
                         "function": {"name": piece[1], "arguments": piece[2]},
                         **({"extra_content": {"google": {"thought_signature": "S"}}} if i == 0 else {})}]}}]}
                    self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")
                return
            for w in ([] if body["model"] == "empty" else ["Paris, ", "sir."]):
                d = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m",
                     "choices": [{"index": 0, "delta": {"content": w}, "finish_reason": None}]}
                self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield (lambda *names: [{"name": n, "model": n, "api_key": "k", "timeout": 0.5 if n == "slow" else 8,
                            "base_url": f"http://127.0.0.1:{s.server_port}/v1"} for n in names]), seen
    s.shutdown()


@pytest.mark.parametrize("bad", ["limited", "badkey", "gone", "empty", "busy", "slow"])
def test_falls_back(server, bad):
    models, _ = server
    assert "".join(Brain(models(bad, "good"), log=lambda s: None).reply("hi")) == "Paris, sir."


def test_limited_model_rests(server):
    models, seen = server
    b = Brain(models("limited", "good"), log=lambda s: None)
    list(b.reply("a"))
    list(b.reply("b"))
    assert [x["model"] for x in seen] == ["limited", "good", "good"]


def test_history_is_sent_and_trimmed(server):
    models, seen = server
    b = Brain(models("good"), max_turns=2)
    for i in range(4):
        b.remember(f"q{i}", f"a{i}")
    list(b.reply("now"))
    assert [m["content"] for m in seen[-1]["messages"][1:]] == ["q2", "a2", "q3", "a3", "now"]


def test_errors_are_speakable(server):
    models, _ = server
    with pytest.raises(BrainError, match="free limit"):
        list(Brain(models("limited"), log=lambda s: None).reply("x"))
    with pytest.raises(BrainError, match="overloaded"):
        list(Brain(models("busy"), log=lambda s: None).reply("x"))
    with pytest.raises(BrainError, match="API key"):
        list(Brain([]).reply("x"))
    down = {"name": "d", "model": "d", "api_key": "k", "base_url": "http://127.0.0.1:9/v1"}
    with pytest.raises(BrainError, match="internet"):
        list(Brain([down], log=lambda s: None).reply("x"))


class Tools:
    specs = [{"type": "function", "function": {"name": "open_app", "parameters": {"type": "object", "properties": {}}}}]

    def __init__(self):
        self.calls = []

    def call(self, name, args):
        self.calls.append((name, args))
        return "ok"


def test_runs_tools_and_returns_signature(server):
    models, seen = server
    t = Tools()
    b = Brain(models("tooler"), log=lambda s: None, tools=t)
    assert "".join(b.reply("open x")) == "Paris, sir."
    assert t.calls == [("open_app", '{"name": "x"}'), ("get_battery", "{}")]
    sent = seen[-1]["messages"][-3]["tool_calls"]
    assert sent[0]["extra_content"]["google"]["thought_signature"] == "S" and "_i" not in sent[0]
    b.remember("open x", "Paris")
    assert "open_app" in b.history[0]["content"] and "open_app" not in b.history[1]["content"]


def test_rejected_tool_messages_are_resent_as_text(server):
    models, seen = server
    t = Tools()
    assert "".join(Brain(models("picky"), log=lambda s: None, tools=t).reply("open x")) == "Paris, sir."
    assert len(t.calls) == 2  # the tools ran once each
    assert "already run" in seen[-1]["messages"][-1]["content"]
