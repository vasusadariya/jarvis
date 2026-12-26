import http.client
import json

import pytest

from jarvis import chrome, hud, screen, tools
from jarvis.mac import ToolError
from jarvis.tools import Toolbox


@pytest.fixture
def bus(monkeypatch, tmp_path):
    monkeypatch.setattr(hud, "PORT", 0)
    b = hud.Bus()
    assert b.start(tmp_path / "token")
    b.port = b._server.server_port
    b.base = b.url.split("8765")[-1].split(":0")[-1]
    yield b
    b.stop()


def get(b, path, host="127.0.0.1"):
    c = http.client.HTTPConnection("127.0.0.1", b.port, timeout=5)
    c.request("GET", path, headers={"host": host})
    return c.getresponse()


def test_only_the_secret_address_works(bus):
    assert get(bus, bus.base).status == 200
    assert get(bus, "/").status == 404 and get(bus, "/wrong/").status == 404
    assert get(bus, bus.base, host="evil.example").status == 404
    assert get(bus, bus.base + "../jarvis/brain.py").status == 404
    assert get(bus, bus.base + "shot.jpg").status == 404  # nothing captured yet


def test_live_feed_and_picture(bus):
    bus.emit("state", value="standby")
    r = get(bus, bus.base + "live")
    assert json.loads(r.readline()[6:]) == {"kind": "state", "value": "standby"}  # sent to late arrivals
    r.readline()
    bus.picture(b"jpeg")
    assert json.loads(r.readline()[6:])["kind"] == "scan"
    assert get(bus, bus.base + "shot.jpg").read() == b"jpeg"


def test_nothing_happens_when_off():
    hud.Bus().emit("state", value="x")
    assert hud.Bus().show() is False


def test_looking_hides_his_window_and_always_brings_it_back(monkeypatch):
    moves = []
    monkeypatch.setattr(tools.bus, "_viewers", [1])
    monkeypatch.setattr(tools.time, "sleep", lambda s: None)
    monkeypatch.setattr(chrome, "script", lambda **q: moves.append(q["minimized"]) or {})
    monkeypatch.setattr(tools.bus, "picture", lambda p: None)
    monkeypatch.setattr(screen, "capture", lambda: b"img")
    t = Toolbox()
    t.call("look_at_screen", '{"question": "what is this?"}')
    assert t.look == (b"img", "what is this?") and moves == [True, False]

    def fail():
        raise ToolError("no permission")
    monkeypatch.setattr(screen, "capture", fail)
    t.look = None
    assert t.call("look_at_screen", '{"question": "x"}').startswith("error") and moves == [True, False] * 2 and t.look is None


def test_capture_leaves_no_file(monkeypatch):
    from pathlib import Path
    made = []

    def run(*a, **k):
        if a[0] == "screencapture":
            made.append(Path(a[-1]))
            made[0].write_bytes(b"pic")
        return ""
    monkeypatch.setattr(screen, "run", run)
    assert screen.capture() == b"pic" and not made[0].exists()
