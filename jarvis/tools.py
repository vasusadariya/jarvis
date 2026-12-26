"""What Jarvis can do on the Mac. Everything here is harmless if triggered by a misheard sentence."""
import difflib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import quote_plus, urlparse

import requests

APP_DIRS = [Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
            Path("/System/Applications/Utilities"), Path.home() / "Applications"]
EXTRA_APPS = {"Safari", "Finder"}  # not always listed in the folders above
WEATHER = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
           51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
           61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
           71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
           82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm",
           96: "thunderstorm with hail", 99: "thunderstorm with heavy hail"}


class ToolError(Exception):
    """The message is given to the model so it can explain or try again."""


def run(*args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except FileNotFoundError:
        raise ToolError("this only works on a Mac") from None
    except subprocess.TimeoutExpired:
        raise ToolError("the Mac did not respond in time") from None
    if p.returncode:
        raise ToolError(p.stderr.strip()[:200] or "the command failed")
    return p.stdout.strip()


def installed_apps():
    return sorted(EXTRA_APPS | {p.stem for d in APP_DIRS if d.is_dir() for p in d.glob("*.app")})


def find_app(name, apps):
    """Match a spoken app name such as 'chrome' to an installed one such as 'Google Chrome'."""
    want = re.sub(r"\W", "", name).lower()
    if not want:
        return None
    keys = {re.sub(r"\W", "", a).lower(): a for a in apps}
    if want in keys:
        return keys[want]
    inside = [a for k, a in keys.items() if want in k]
    if inside:
        return min(inside, key=len)
    close = difflib.get_close_matches(want, keys, n=1, cutoff=0.8)
    return keys[close[0]] if close else None


def open_app(name):
    apps = installed_apps()
    app = find_app(name, apps)
    if not app:
        near = difflib.get_close_matches(name, apps, n=4, cutoff=0.4)
        raise ToolError(f"no installed app matches '{name}'. Similar: {', '.join(near) or 'none'}")
    run("open", "-a", app)
    return f"opened {app}"


def open_website(url):
    if "://" not in url:
        url = "https://" + url
    u = urlparse(url)
    if u.scheme not in ("http", "https") or "." not in u.netloc:
        raise ToolError("that is not a web address")
    run("open", url)
    return f"opened {u.netloc}"


def search_in_browser(query, site="google"):
    base = {"youtube": "https://www.youtube.com/results?search_query=",
            "google": "https://www.google.com/search?q="}.get(site)
    if not base:
        raise ToolError("site must be google or youtube")
    run("open", base + quote_plus(query))
    return f"opened {site} results for '{query}' in the browser. You cannot see the results"


def set_volume(level=None, change=None):
    if level is None:
        if change not in ("up", "down"):
            raise ToolError("give a level from 0 to 100, or change as up or down")
        now = run("osascript", "-e", "output volume of (get volume settings)")
        if not now.isdigit():
            raise ToolError("this sound output has no volume control")
        level = int(now) + (15 if change == "up" else -15)
    level = max(0, min(100, int(level)))
    run("osascript", "-e", f"set volume output volume {level}")
    return f"volume is now {level} percent"


def get_battery():
    out = run("pmset", "-g", "batt")
    m = re.search(r"(\d+)%; ([^;]+)", out)
    if not m:
        raise ToolError("no battery information")
    return f"{m[1]} percent, {m[2]}"


def get_json(url, **params):
    try:
        r = requests.get(url, params=params, timeout=6)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError):
        raise ToolError("the weather service did not respond") from None


def get_weather(city=None, home=None):
    city = (city or home or "").strip()
    if not city:
        raise ToolError("ask the user which city")
    places = get_json("https://geocoding-api.open-meteo.com/v1/search", name=city, count=1).get("results")
    if not places:
        raise ToolError(f"no place called '{city}' was found")
    p = places[0]
    w = get_json("https://api.open-meteo.com/v1/forecast", latitude=p["latitude"], longitude=p["longitude"],
                 timezone="auto", forecast_days=3,
                 current="temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                 daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max")
    try:
        c, d = w["current"], w["daily"]
        lines = [f"{p['name']}, {p.get('admin1', '')}, {p.get('country', '')} now: {WEATHER.get(c['weather_code'], 'unknown')}, "
                 f"{c['temperature_2m']} C, feels like {c['apparent_temperature']} C, humidity {c['relative_humidity_2m']}%, "
                 f"wind {c['wind_speed_10m']} km/h."]
        for i, day in enumerate(d["time"]):
            lines.append(f"{day}: {WEATHER.get(d['weather_code'][i], 'unknown')}, {d['temperature_2m_min'][i]} to "
                         f"{d['temperature_2m_max'][i]} C, rain chance {d['precipitation_probability_max'][i]}%.")
    except (KeyError, IndexError, TypeError):
        raise ToolError("the weather service sent an unexpected reply") from None
    return " ".join(lines)


def spec(name, description, required=(), /, **props):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props, "required": list(required)}}}


def text(description, **extra):
    return {"type": "string", "description": description, **extra}


class Toolbox:
    def __init__(self, home_city=""):
        self._tools = {"open_app": open_app, "open_website": open_website, "search_in_browser": search_in_browser,
                       "set_volume": set_volume, "get_battery": get_battery,
                       "get_weather": lambda city=None: get_weather(city, home_city)}
        self.specs = [
            spec("open_app", "Open an application on the user's Mac.", ["name"], name=text("App name, e.g. Google Chrome")),
            spec("open_website", "Open a website in the browser.", ["url"], url=text("e.g. github.com")),
            spec("search_in_browser", "Show search results in the browser. You will not see them yourself.", ["query"],
                 query=text("What to search for"), site=text("Default google", enum=["google", "youtube"])),
            spec("set_volume", "Set the Mac's volume. Give either level or change. Level 0 mutes.",
                 level={"type": "integer", "description": "0 to 100"}, change=text("Relative", enum=["up", "down"])),
            spec("get_battery", "Battery level and charging state of the Mac."),
            spec("get_weather", "Current weather and a three day forecast.",
                 city=text("Leave out for the user's home city")),
        ]

    def call(self, name, arguments):
        """Run a tool. Always returns text, never raises."""
        try:
            fn = self._tools.get(name)
            if not fn:
                return f"error: there is no tool called {name}"
            args = json.loads(arguments or "{}") or {}
            if not isinstance(args, dict):
                return "error: wrong arguments"
            return fn(**{k: v for k, v in args.items() if v is not None})
        except ToolError as e:
            return f"error: {e}"
        except (TypeError, ValueError, AttributeError):
            return "error: wrong arguments"
