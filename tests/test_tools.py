import pytest

from jarvis import tools
from jarvis.tools import Toolbox, find_app

APPS = ["Google Chrome", "Visual Studio Code", "Spotify", "Notes", "Safari", "WhatsApp"]


@pytest.fixture
def ran(monkeypatch):
    log = []

    def run(*a):
        log.append(a)
        return "50" if "output volume of" in a[-1] else ""
    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(tools, "installed_apps", lambda: APPS)
    return log


@pytest.mark.parametrize("said,app", [("chrome", "Google Chrome"), ("Whats App", "WhatsApp"), ("spotifi", "Spotify"),
                                      ("visual studio code", "Visual Studio Code"), ("photoshop", None), ("", None)])
def test_find_app(said, app):
    assert find_app(said, APPS) == app


def test_actions(ran):
    t = Toolbox()
    assert t.call("open_app", '{"name": "chrome"}') == "opened Google Chrome"
    assert t.call("set_volume", '{"change": "up", "level": null}') == "volume is now 65 percent"
    assert t.call("set_volume", '{"level": 500}') == "volume is now 100 percent"
    assert t.call("search_in_browser", '{"query": "a&b c", "site": "youtube"}').startswith("opened youtube")
    assert ran[-1] == ("open", "https://www.youtube.com/results?search_query=a%26b+c")


@pytest.mark.parametrize("name,args", [("open_app", '{"name": "nope"}'), ("open_website", '{"url": "file:///etc/passwd"}'),
                                       ("open_website", '{"url": "javascript:alert(1)"}'), ("rm", "{}"),
                                       ("open_app", "{bad"), ("open_app", "[1]"), ("open_app", "{}"),
                                       ("set_volume", "{}"), ("get_weather", "{}")])
def test_bad_calls_are_errors_and_run_nothing(ran, name, args):
    assert Toolbox().call(name, args).startswith("error")
    assert ran == []


def test_weather(monkeypatch):
    def fake(url, **p):
        if "geocoding" in url:
            return {"results": [{"name": p["name"], "latitude": 21.2, "longitude": 72.8, "country": "India"}]}
        return {"current": {"weather_code": 0, "temperature_2m": 27.1, "apparent_temperature": 28, "relative_humidity_2m": 40,
                            "wind_speed_10m": 9}, "daily": {"time": ["2026-12-26"], "weather_code": [61],
                "temperature_2m_min": [15], "temperature_2m_max": [30], "precipitation_probability_max": [5]}}
    monkeypatch.setattr(tools, "get_json", fake)
    out = Toolbox("Surat").call("get_weather", "{}")
    assert "Surat" in out and "clear sky" in out and "27.1 C" in out and "light rain" in out


PS = """/sbin/launchd
/System/Applications/Notes.app/Contents/MacOS/Notes
/Applications/Google Chrome.app/Contents/MacOS/Google Chrome
/Applications/Google Chrome.app/Contents/Frameworks/X.framework/Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper
/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/MacOS/Safari
/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder
/Applications/Tray.app/Contents/MacOS/Tray
/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"""


@pytest.fixture
def mac(monkeypatch):
    """A pretend Mac: ps lists the apps above, and quitting removes one unless it is stubborn."""
    state = {"ps": PS.splitlines(), "quit": [], "stubborn": set(), "error": None}

    def run(*a, timeout=10):
        if a[0] == "ps":
            return "\n".join(state["ps"]) if "-axww" in a else "1 /sbin/launchd"
        if state["error"]:
            raise tools.ToolError(state["error"])
        state["quit"].append(a[-1])
        if a[-1] not in state["stubborn"]:
            state["ps"] = [x for x in state["ps"] if not x.startswith(a[-1] + "/")]
        return ""
    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(tools.time, "sleep", lambda s: None)
    monkeypatch.setattr(tools, "installed_apps", lambda: APPS)
    monkeypatch.setattr(tools, "has_window", lambda b: "Tray" not in b)
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    return state


def test_running_apps(mac):
    assert sorted(tools.running_apps()) == ["Google Chrome", "Notes", "Safari", "Terminal", "Tray"]


def test_simple_app_closes_at_once(mac):
    assert Toolbox().call("close_app", '{"name": "notes"}') == "Notes is closed."
    assert mac["quit"] == ["/System/Applications/Notes.app"]


def test_browser_needs_yes(mac):
    t = Toolbox()
    t.call("close_app", '{"name": "chrome"}')
    assert mac["quit"] == [] and t.question() == "Shall I close Google Chrome, sir?"
    assert t.confirm("Yes, please.") == "Google Chrome is closed."
    assert t.pending == []


@pytest.mark.parametrize("said", ["No.", "no thanks", "don't", "What time is it?", "yes but not chrome", "yesterday"])
def test_anything_else_closes_nothing(mac, said):
    t = Toolbox()
    t.call("close_app", '{"name": "chrome"}')
    t.confirm(said)
    assert mac["quit"] == [] and t.pending == []


def test_old_question_expires(mac):
    t = Toolbox()
    t.call("close_app", '{"name": "chrome"}')
    t._asked -= 60
    assert t.confirm("yes") is None and mac["quit"] == []


def test_never_closes_its_own_terminal(mac):
    assert "shut you down" in Toolbox().call("close_app", '{"name": "terminal"}')


def test_close_everything_except(mac):
    t = Toolbox()
    t.call("close_all_apps", '{"keep": ["chrome"]}')
    assert t.question() == "Shall I close Notes and Safari, sir?"
    assert t.confirm("yes") == "All closed."
    assert sorted(tools.running_apps()) == ["Google Chrome", "Terminal", "Tray"]


def test_unknown_app_to_keep_stops_everything(mac):
    t = Toolbox()
    assert t.call("close_all_apps", '{"keep": ["blorptron"]}').startswith("error") and not t.pending


def test_not_open_save_dialog_and_permission(mac):
    assert "is not open" in Toolbox().call("close_app", '{"name": "spotify"}')
    mac["stubborn"].add("/System/Applications/Notes.app")
    assert "still open" in Toolbox().call("close_app", '{"name": "notes"}')
    mac["error"] = "Not authorized to send Apple events to Notes. (-1743)"
    assert "Automation" in Toolbox().call("close_app", '{"name": "notes"}')


def test_has_window(tmp_path):
    import plistlib
    for name, info, want in (("A", {}, True), ("B", {"LSUIElement": True}, False), ("C", {"LSUIElement": "1"}, False)):
        d = tmp_path / f"{name}.app" / "Contents"
        d.mkdir(parents=True)
        (d / "Info.plist").write_bytes(plistlib.dumps(info))
        assert tools.has_window(d.parent) is want
