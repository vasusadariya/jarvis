"""Instant requests, racing models, and knowing when the user has finished."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from jarvis import tools
from jarvis.app import TRAILS_OFF
from jarvis.brain import Brain
from jarvis.config import ROOT
from jarvis.ears import FRAME, RATE, Listener
from jarvis.protocols import Protocols
from jarvis.reflexes import Reflexes, number
from jarvis.reminders import Reminders
from jarvis.replies import spoken_result
from jarvis.tools import Toolbox
from jarvis.voice import sentences
from jarvis.watch import Watch

APPS = ["Google Chrome", "Notes", "Visual Studio Code", "Spotify", "System Settings", "Mail"]


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "installed_apps", lambda: APPS)
    b = Toolbox("Surat", reminders=Reminders(tmp_path / "r.db"), watch=Watch("sir"), research=object(),
                protocols=Protocols(ROOT / "protocols.toml", tmp_path / "p.json"))
    b.ran = []
    monkeypatch.setattr(tools, "run", lambda *a, **k: b.ran.append(a) or ("50" if "output volume of" in a[-1] else ""))
    return b


@pytest.mark.parametrize("said,tool,args", [
    ("Open Chrome.", "open_app", {"name": "Google Chrome"}), ("can you please open VS Code", "open_app", {"name": "Visual Studio Code"}),
    ("Open GitHub.", "open_website", {"urls": ["github.com"]}), ("open github.com", "open_website", {"urls": ["github.com"]}),
    ("Volume to 30.", "set_volume", {"level": 30}), ("set the volume to thirty five percent", "set_volume", {"level": 35}),
    ("louder", "set_volume", {"change": "up"}), ("turn it down", "set_volume", {"change": "down"}), ("Mute.", "set_volume", {"level": 0}),
    ("Close notes", "close_app", {"name": "Notes"}), ("close this tab", "browser", {"action": "close"}), ("Go back.", "browser", {"action": "back"}),
    ("scroll down", "browser", {"action": "scroll_down"}), ("pause the video", "browser", {"action": "play_pause"}),
    ("How much battery is left?", "get_battery", {}), ("search youtube for lo-fi music", "search_in_browser", {"query": "lo-fi music", "site": "youtube"}),
    ("Set a timer for ten minutes.", "set_reminder", {"message": "your timer is up", "in_minutes": 10}),
    ("remind me in half an hour to call Mum", "set_reminder", {"message": "call mum", "in_minutes": 30}),
    ("remind me to stretch in 2 minutes", "set_reminder", {"message": "stretch", "in_minutes": 2}),
    ("Don't disturb me for an hour.", "stay_quiet", {"minutes": 60}), ("Open the report.", "research_task", {"action": "open"}),
    ("hide your display", "display", {"action": "hide"})])
def test_everyday_requests_need_no_model(box, said, tool, args):
    assert Reflexes(box, "Surat").match(said).calls == [(tool, args)]


def test_several_at_once(box):
    r = Reflexes(box).match("Open Notes, GitHub and YouTube.")
    assert r.calls == [("open_app", {"name": "Notes"}), ("open_website", {"urls": ["github.com", "youtube.com"]})]


@pytest.mark.parametrize("said", [
    "Open my JobRadar project.", "Open the door for new ideas", "open the file I edited yesterday", "Open Notes and write a poem", "Close the deal with them",
    "What time is my meeting?", "What time is it in New York?", "How is the weather in Delhi?", "Volume of a sphere with radius 3?", "volume to potato",
    "Remind me to call Mum at 8", "Remind me in the morning to run", "What day is Diwali?", "search for a job", "Go back to what you said about Python",
    "How do I pause a Docker container?", "Set a timer", "Is my battery bad?", "Play some jazz", "close", "open", "Time flies", "Tell me a story"])
def test_anything_unusual_is_left_to_the_model(box, said):
    r = Reflexes(box, "Surat").match(said)
    assert r is None or (said == "search for a job" and r.calls[0][0] == "search_in_browser"), said


def test_numbers():
    assert [number(w) for w in ("twenty five", "ten", "1.5", "a", "potato")] == [25, 10, 1.5, 1, None]


def test_weather_from_memory(box, monkeypatch):
    asked = []

    def get(url, **p):
        asked.append(url)
        if "geocoding" in url:
            return {"results": [{"name": "Surat", "latitude": 1, "longitude": 2}]}
        return {"current": {"temperature_2m": 24.4, "weather_code": 0}, "daily": {"time": ["2026-12-27", "2026-12-28"], "weather_code": [0, 63],
                "temperature_2m_max": [31, 28], "temperature_2m_min": [17, 18], "precipitation_probability_max": [0, 70]}}
    monkeypatch.setattr(tools, "get_json", get)
    monkeypatch.setattr(tools, "_forecasts", {})
    r = Reflexes(box, "Surat")
    assert r.match("Will it rain tomorrow?").say([]) == "Quite likely, sir. The chance of rain tomorrow is 70 percent. I would take an umbrella."
    assert r.match("What's the weather?").say([]).startswith("It is 24 degrees in Surat with clear sky, sir.") and len(asked) == 2


def test_wording_of_results():
    assert spoken_result("set_volume", "volume is now 30 percent", "sir") == "Volume at 30 percent."
    assert spoken_result("open_website", "opened github.com, mail.google.com and x.com", "sir") == "Opening GitHub, Gmail and X."
    assert spoken_result("set_reminder", "set: 'your timer is up' today at 8:10 PM", "sir") == "Timer set, sir. It ends at 8:10 PM."
    assert spoken_result("set_reminder", "set: 'apply' tomorrow at 9 AM, repeating weekdays", "sir") == "I shall remind you tomorrow at 9 AM, on weekdays: apply."
    assert spoken_result("open_app", "error: no such app", "sir") is None and spoken_result("get_weather", "hot", "sir") is None


def test_he_starts_speaking_at_the_first_clause():
    assert list(sentences(["The Acme 14 is the best choice, and it costs 58,990 rupees. It ", "is light."], quick=True)) == [
        "The Acme 14 is the best choice,", "and it costs 58,990 rupees.", "It is light."]
    assert list(sentences(["I am still working on phones, sir. Wait."], quick=True)) == ["I am still working on phones, sir.", "Wait."]
    assert list(sentences(["Yes, sir. Done."], quick=True)) == ["Yes, sir.", "Done."]


def test_only_fitting_tools_are_sent(box):
    def names(t):
        return {s["function"]["name"] for s in box.choose(t)}
    assert "run_protocol" not in names("who won the match") and "more_tools" in names("who won the match")
    assert {"save_protocol", "set_volume"} <= names("create a protocol that mutes the sound")
    assert "set_volume" in names("make it 40 [Tools run: set_volume {}: volume is now 20]")
    assert len(json.dumps(box.choose("who won the match"))) < len(json.dumps(box.specs)) * 0.6
    assert set(box._tools) >= {t for _, g in tools.GROUPS for t in g.split() if t in box._tools}


def test_unfinished_sentences():
    assert TRAILS_OFF.search("Open Chrome and") and TRAILS_OFF.search("Remind me to.") and not TRAILS_OFF.search("Open Chrome.")


class Mic:
    """Loud noise for speech and silence otherwise, from a list of (speaking, seconds)."""

    def __init__(self, *parts):
        rng = np.random.default_rng(3)
        self.a = np.concatenate([(rng.normal(0, 1, int(s * RATE)) * 3000 if on else np.zeros(int(s * RATE))) for on, s in parts] + [np.zeros(10 * RATE)]).astype(np.int16)
        self.used = 0

    def read(self):
        self.used += FRAME
        return self.a[self.used - FRAME:self.used]


@pytest.fixture
def listener(monkeypatch):
    """The real listener with a detector that simply goes by loudness, so that timing can be tested exactly."""
    class Seg:
        def __init__(self, start, samples):
            self.start, self.samples = start, samples

    class Vad:
        def __init__(self):
            self.reset()

        def reset(self):
            self.n, self.q, self.begin, self.quiet, self.buf = 0, [], None, 0, []

        def accept_waveform(self, x):
            loud = np.abs(x).max() > 0.01
            if loud:
                self.begin = self.n if self.begin is None else self.begin
                self.quiet = 0
            elif self.begin is not None:
                self.quiet += len(x)
                if self.quiet >= 0.3 * RATE:
                    self.q.append(Seg(self.begin, np.zeros(self.n + len(x) - self.quiet - self.begin)))
                    self.begin = None
            self.n += len(x)

        def empty(self):
            return not self.q

        def pop(self):
            self.q.pop(0)

        front = property(lambda self: self.q[0])

        def is_speech_detected(self):
            return self.begin is not None
    li = Listener.__new__(Listener)
    li.max_seconds, li.end_silence, li._vad, li._window = 30, 0.7, Vad(), 512
    return li


def test_a_clear_request_ends_after_a_short_silence(listener):
    m = Mic((0, 1), (1, 1))
    audio = listener.record(m, 6, lambda a: 0.3)
    assert abs(m.used / RATE - 2.3) < 0.25 and abs(len(audio) / RATE - 1.42) < 0.15


def test_a_pause_in_the_middle_does_not_cut_him_off(listener):
    m, seen = Mic((0, 1), (1, 1), (0, 0.5), (1, 1)), []

    def patience(a):
        seen.append(len(a) / RATE)
        return 0.7 if len(seen) == 1 else 0.3
    audio = listener.record(m, 6, patience)
    assert len(seen) == 2 and len(audio) / RATE > 2.6 and m.used / RATE < 4.1  # one sentence, both halves


def test_no_speech(listener):
    assert listener.record(Mic((0, 3)), 2) is None


@pytest.fixture
def api():
    """Models that differ only in how long they take, given in milliseconds by their name, e.g. 'm1500'."""
    seen = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            seen.append((body["model"], self.client_address[1], body))
            time.sleep(int(body["model"][1:].split("-")[0]) / 1000)
            tool = body["model"].endswith("-volume") and not any(x["role"] == "tool" for x in body["messages"])
            more = body["model"].endswith("-more") and len(body["tools"]) < 12
            call = ("set_volume", '{"level": 30}') if tool else ("more_tools", "{}") if more else None
            delta = {"tool_calls": [{"index": 0, "id": "a", "function": {"name": call[0], "arguments": call[1]}}]} if call else {"content": f"I am {body['model']}."}
            d = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [{"index": 0, "finish_reason": None, "delta": delta}]}
            out = f"data: {json.dumps(d)}\n\ndata: [DONE]\n\n".encode()
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            try:
                self.wfile.write(out)
            except OSError:
                pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield (lambda *n: [{"name": x, "model": x, "api_key": "k", "base_url": f"http://127.0.0.1:{s.server_port}/v1"} for x in n]), seen
    s.shutdown()


def timed(brain, text="hello"):
    t = time.time()
    return "".join(brain.reply(text)), time.time() - t


def test_a_slow_model_is_overtaken(api):
    models, seen = api
    b = Brain(models("m3000", "m50"), log=lambda s: None)
    said, took = timed(b)
    assert said == "I am m50." and took < 1.6
    timed(b)
    said, took = timed(b)  # after losing twice it goes to the back
    assert said == "I am m50." and took < 0.5


def test_a_quick_model_is_not_raced(api):
    models, seen = api
    assert timed(Brain(models("m100", "m50"), log=lambda s: None))[0] == "I am m100." and len(seen) == 1


def test_one_connection_is_kept(api):
    models, seen = api
    b = Brain(models("m10"), log=lambda s: None)
    for _ in range(3):
        timed(b)
    assert len({port for _, port, _ in seen}) == 1


def test_simple_actions_take_one_round(api, box):
    models, seen = api
    b = Brain(models("m10-volume"), log=lambda s: None, tools=box)
    assert timed(b, "make the sound a third")[0] == "Volume at 30 percent." and len(seen) == 1
    assert timed(b, "make the sound a third and tell me a joke")[0] == "I am m10-volume." and len(seen) == 3  # more to do, so he goes on


def test_missing_tools_can_be_asked_for(api, box):
    models, seen = api
    b = Brain(models("m10-more"), log=lambda s: None, tools=box)
    assert timed(b, "hello")[0] == "I am m10-more." and len(seen) == 2 and len(seen[1][2]["tools"]) == len(box.specs)


def test_a_reflex_is_remembered(box):
    b = Brain([], tools=box)
    b.note("open notes", "Notes is open, sir.", ['open_app {"name": "Notes"}: opened Notes'])
    assert "opened Notes" in b.history[0]["content"]


def test_thinking_ahead(api, box):
    models, seen = api
    b = Brain(models("m400"), log=lambda s: None, tools=box)
    b.ahead("what is a monad")
    time.sleep(0.3)
    said, took = timed(b, "what is a monad")
    assert said == "I am m400." and took < 0.25 and len(seen) == 1
    b.ahead("what is")
    assert timed(b, "what is the time in Tokyo")[0] == "I am m400." and len(seen) == 3  # he had not finished, so it is asked afresh


def test_thinking_ahead_does_nothing_by_itself(api, box):
    models, seen = api
    b = Brain(models("m10-volume"), log=lambda s: None, tools=box)
    b.ahead("make the sound a third")
    time.sleep(0.3)
    assert box.ran == []
    b.forget_ahead()
    assert timed(b, "make the sound a third")[0] == "Volume at 30 percent." and len(seen) == 2


def test_small_noises_do_not_end_the_conversation():
    from jarvis.app import App

    class Ears:
        def __init__(self, sounds):
            self.sounds, self.waits = list(sounds), []

        def record(self, mic, wait, patience=None):
            self.waits.append(wait)
            return self.sounds.pop(0) if self.sounds else None

    app = App.__new__(App)
    app.mic, app._heard, app._ended = None, (0, ""), None
    app.understood = lambda audio: audio
    app.listener = Ears(["[BLANK_AUDIO]", "(clicking)", "[noise]", "Open Notes."])
    assert app.hear(6) == "Open Notes."
    assert app.listener.waits == sorted(app.listener.waits, reverse=True) and app.listener.waits[0] <= 6  # one shared time limit
    app.listener = Ears(["[noise]"] * 3)
    assert app.hear(6) is None
