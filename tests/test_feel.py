"""Initiative, protocols and never leaving dead air."""
import json
import time
from datetime import datetime, timedelta

import pytest

from jarvis import app, tools
from jarvis.config import ROOT
from jarvis.protocols import Protocols
from jarvis.tools import Toolbox
from jarvis.watch import Watch, duration

CALM = {"battery": 80, "charging": False, "memory": 50, "hungry": None, "idle": 5, "meeting": False}


class Clock:
    def __init__(self, *when):
        self.t = datetime(*when)

    def __call__(self):
        return self.t


def said(w, **r):
    return [t for t, _ in w.check({**CALM, **r})]


def test_battery_warnings_are_exact_and_do_not_nag():
    c = Clock(2026, 12, 27, 13)
    w = Watch("sir", now=c)
    assert said(w) == []
    assert said(w, battery=19.6) == ["Sir, the battery is at 20 percent. I would suggest a charger."]
    assert said(w, battery=15) == []
    assert said(w, battery=9) == ["Battery at 9 percent, sir. Charger, now."] and said(w, battery=8) == []
    assert said(w, battery=9, charging=True) == []
    c.t += timedelta(hours=2)
    assert len(said(w, battery=18)) == 1  # charged since, so it counts again


def test_silence_is_respected_except_for_the_last_warning():
    c = Clock(2026, 12, 27, 13)
    w = Watch("sir", now=c)
    w.hush(60)
    assert said(w, battery=19) == [] and len(said(w, battery=10)) == 1 and said(w, battery=9) == []


def test_long_and_late_work():
    c = Clock(2026, 12, 27, 13)
    w = Watch("sir", now=c)
    c.t += timedelta(hours=3, minutes=5)
    assert "3 hours and 5 minutes" in said(w)[0] and said(w) == []
    said(w, idle=700)  # a break starts the count again
    c.t += timedelta(hours=2)
    assert said(w) == []
    c.t = datetime(2026, 12, 28, 1, 40)
    assert said(w)[0].startswith("It is 1:40 AM, sir") and said(w) == []


def test_memory_needs_to_stay_full():
    w = Watch("sir", now=Clock(2026, 12, 27, 13))
    r = {"memory": 95.2, "hungry": ("Google Chrome", 3.14)}
    assert [len(said(w, **r)) for _ in range(5)] == [0, 0, 0, 1, 0]


def test_events_once_and_never_in_the_chat(monkeypatch):
    class Cal:
        connected = True

        def events(self, day):
            return [(datetime(2026, 12, 27, 13, 9), "Doctor", False), (datetime(2026, 12, 27), "Holiday", True)]
    w = Watch("sir", Cal(), now=Clock(2026, 12, 27, 13))
    found = w.check(CALM)
    assert found[0][0] == "Sir, Doctor begins in 9 minutes." and len(found) == 1 and w.check(CALM) == []
    noted = []

    class Fake(app.App):
        def __init__(self):
            self.watch, self.reminders, self.address, self.mic = w, None, "sir", None
            self.tasks = None
            self.chime = lambda: None
            self.brain = type("B", (), {"note_reminder": lambda s, t: noted.append(t)})()

        def say(self, pieces):
            self.spoken = list(pieces)

        def hear(self, wait):
            return None
    monkeypatch.setattr(app, "notify", lambda t: None)
    monkeypatch.setattr(app, "wait_quiet", lambda m: None)
    w._queue = found
    a = Fake()
    assert a.due() and a.announce() and "Doctor" in a.spoken[0] and noted == ["An event is about to begin."] and not a.due()


def test_duration():
    assert [duration(x) for x in (20, 60, 3600, 7260)] == ["a moment", "1 minute", "1 hour", "2 hours and 1 minute"]


class Slow:
    """A brain with chosen pauses. A name in brackets is a tool about to run."""

    def __init__(self, *script):
        self.script, self.on_tool = script, None

    def reply(self, text):
        for x in self.script:
            if isinstance(x, float):
                time.sleep(x)
            elif x.startswith("["):
                self.on_tool(x[1:-1])
            else:
                yield x


def talk(*script, patience=0.15):
    remarks = set()
    return list(app.with_company(Slow(*script), "q", "sir", remarks, patience)), remarks


def test_quick_answers_get_no_remark():
    assert talk("Paris, ", "sir.") == (["Paris, ", "sir."], set())


def test_slow_answers_get_exactly_one():
    out, remarks = talk(0.5, "Paris.")
    assert len(out) == 2 and out[0].strip() in remarks and out[1] == "Paris."


def test_slow_tools_are_mentioned_at_once_and_fast_ones_are_not():
    out, _ = talk("[look_at_screen]", 0.4, "[read_page]", "Done.")
    assert out[0].strip() in app.WORKING["look_at_screen"] and out[1:] == ["Done."]
    assert talk("[open_app]", "Opened.")[0] == ["Opened."]


@pytest.fixture
def box(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(tools, "run", lambda *a, **k: ran.append(a) or "")
    monkeypatch.setattr(tools, "installed_apps", lambda: ["Notes"])
    monkeypatch.setattr(tools, "running_apps", lambda: {"Notes": "/Applications/Notes.app"})
    monkeypatch.setattr(tools, "own_app", set)
    monkeypatch.setattr(tools, "has_window", lambda b: True)
    b = Toolbox(protocols=Protocols(ROOT / "protocols.toml", tmp_path / "p.json"), watch=Watch("sir"))
    b.ran = ran
    return b


@pytest.mark.parametrize("text,name", [("Work mode.", "work mode"), ("activate work mode", "work mode"), ("Initiate the clean slate protocol", "clean slate"),
                                       ("clean slate", "clean slate"), ("start study mode please", "study mode"), ("work", None),
                                       ("How does work mode affect my battery?", None), ("I have to study", None)])
def test_calling_a_protocol(box, text, name):
    found = box.protocols.called(text)
    assert (found and found[0]) == name


def test_running_reports_what_failed(box):
    out = box.call("run_protocol", '{"name": "work mode"}')
    assert "Visual Studio Code" in out and ("open", "https://github.com") in box.ran
    assert box.call("run_protocol", '{"name": "study"}') == "Study mode, sir. I shall keep quiet for an hour."
    assert box.watch.quiet_until


def test_clean_slate_still_asks(box):
    box.call("run_protocol", '{"name": "clean slate"}')
    assert box.question() == "Shall I close Notes, sir?"


def test_making_and_deleting_one(box):
    make = {"name": "Coding mode", "steps": [{"tool": "open_app", "settings": '{"name": "Notes"}'}, {"tool": "set_volume", "settings": '{"level": 30}'}]}
    assert box.call("save_protocol", json.dumps(make)).startswith("saved") and box.ran == []
    assert box.protocols.called("coding mode") and box.call("run_protocol", '{"name": "coding"}') == "coding mode is running"
    assert box.call("delete_protocol", '{"name": "coding mode"}').startswith("deleted")
    assert box.call("delete_protocol", '{"name": "work mode"}').startswith("error")


@pytest.mark.parametrize("step", [{"tool": "type_text", "settings": '{"text": "x"}'}, {"tool": "open_app", "settings": '{"nope": 1}'}, {"tool": "open_app", "settings": "{bad"}])
def test_unsafe_or_broken_steps_are_refused(box, step):
    assert box.call("save_protocol", json.dumps({"name": "x", "steps": [step]})).startswith("error")
