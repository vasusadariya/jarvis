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
