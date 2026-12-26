import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jarvis.brain import Brain, BrainError
from jarvis.memory import Memory
from jarvis.tools import Toolbox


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
            if m == "planner" and body["messages"][-1]["role"] == "user":
                d = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [
                    {"index": 0, "finish_reason": None, "delta": {"tool_calls": [{"index": 0, "id": "a", "function": {
                        "name": "read_calendar", "arguments": '{"first_day": "2026-12-28"}'}}]}}]}
                self.wfile.write(f"data: {json.dumps(d)}\n\ndata: [DONE]\n\n".encode())
                return
            if m == "seer" and isinstance(body["messages"][-1]["content"], str):
                d = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [
                    {"index": 0, "finish_reason": None, "delta": {"tool_calls": [{"index": 0, "id": "a", "function": {
                        "name": "look_at_screen", "arguments": '{"question": "what is wrong?"}'}}]}}]}
                self.wfile.write(f"data: {json.dumps(d)}\n\ndata: [DONE]\n\n".encode())
                return
            if m == "closer" and body["messages"][-1]["role"] == "user":
                d = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [
                    {"index": 0, "finish_reason": None, "delta": {"tool_calls": [{"index": 0, "id": "a", "function": {
                        "name": "close_app", "arguments": '{"name": "chrome"}'}}]}}]}
                self.wfile.write(f"data: {json.dumps(d)}\n\ndata: [DONE]\n\n".encode())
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


class Tools(Toolbox):
    def __init__(self):
        super().__init__()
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


@pytest.mark.parametrize("answer,closed,says", [("Yes, please.", 1, "is closed"), ("No, leave it.", 0, "left everything"),
                                                ("What is the capital of France?", 0, "Shall I")])
def test_closing_waits_for_a_yes(server, monkeypatch, answer, closed, says):
    from jarvis import tools
    done = []
    monkeypatch.setattr(tools, "running_apps", lambda: {"Google Chrome": "/Applications/Google Chrome.app"})
    monkeypatch.setattr(tools, "own_app", lambda: {"Terminal"})
    monkeypatch.setattr(tools, "quit_app", lambda n, b: done.append(n) or f"{n} is closed.")
    models, seen = server
    b = Brain(models("closer"), log=lambda s: None, tools=Toolbox())
    assert "".join(b.reply("close chrome")) == "Shall I close Google Chrome, sir?"
    assert done == []
    assert says in "".join(b.reply(answer))
    assert len(done) == closed


def test_only_matching_notes_are_sent_and_forgetting_clears_the_chat(server, tmp_path):
    models, seen = server
    m = Memory(tmp_path / "m.db")
    m.add("The user's project review is on Friday 1 January 2027.")
    m.add("The user's favourite food is dosa.")
    b = Brain(models("good"), log=lambda s: None, tools=Toolbox(memory=m))
    list(b.reply("When is my review?"))
    system = seen[-1]["messages"][0]["content"]
    assert "1 January 2027" in system and "dosa" not in system
    b.remember("When is my review?", "Friday, sir.")
    assert b.tools.call("forget", '{"number": 1}').startswith("waiting")
    b.tools.pending and list(b.reply("Yes."))
    b.remember("Yes.", "Forgotten.")
    assert b.history == [] and [f[1] for f in m.all()] == ["The user's favourite food is dosa."]


def test_calendar_events_never_reach_the_model(server):
    from datetime import datetime

    class Cal:
        connected = True

        def events(self, first, days):
            return [(datetime(2026, 12, 28, 15), "Secret surgery", False)]
    models, seen = server
    b = Brain(models("planner"), log=lambda s: None, tools=Toolbox(calendar=Cal()))
    said = "".join(b.reply("what is on Monday?"))
    assert "At 3 PM, Secret surgery." in said
    b.remember("what is on Monday?", said)
    list(b.reply("and what else?"))
    assert "surgery" not in json.dumps(seen) and len(seen) == 2


def test_looking_at_the_screen(server, monkeypatch):
    from jarvis import screen
    monkeypatch.setattr(screen, "capture", lambda: b"PIC")
    models, seen = server
    ms = models("seer", "busy", "good")
    ms[1]["vision"] = ms[2]["vision"] = True
    b = Brain(ms, log=lambda s: None, tools=Toolbox())
    assert "".join(b.reply("what is wrong here?")) == "Paris, sir."
    assert [x["model"] for x in seen] == ["seer", "busy", "good"]  # a busy model is passed over
    question, picture = seen[-1]["messages"][-1]["content"]
    assert question["text"] == "what is wrong?" and picture["image_url"]["url"] == "data:image/jpeg;base64,UElD"
    b.remember("what is wrong here?", "Paris, sir.")
    assert "UElD" not in json.dumps(b.history) and b.tools.look is None


def test_no_model_that_can_see(server, monkeypatch):
    from jarvis import screen
    monkeypatch.setattr(screen, "capture", lambda: b"PIC")
    models, _ = server
    assert "Gemini key" in "".join(Brain(models("seer"), log=lambda s: None, tools=Toolbox()).reply("look"))
