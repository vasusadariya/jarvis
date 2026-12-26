"""What Jarvis can do on the Mac.

Anything that could cost the user something is not run straight away. It is queued in Toolbox.pending,
and only a spoken yes, checked by code and not by the model, runs it."""
import difflib
import json
import os
import plistlib
import re
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus, urlencode, urlparse

import requests

from .agenda import CalendarError, describe
from .memory import SECRET, show
from .reminders import REPEATS, next_time, spoken
from .reminders import show as show_reminders

APP_DIRS = [Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
            Path("/System/Applications/Utilities"), Path.home() / "Applications"]
EXTRA_APPS = {"Safari", "Finder"}  # not always listed in the folders above
# Closing these can end a call, a download or running work, so ask first.
ASK_FIRST = re.compile(r"chrome|safari|firefox|brave|\barc\b|edge|opera|vivaldi|\bdia\b|comet|terminal|iterm|warp|ghostty|kitty|"
                       r"alacritty|visual studio|vscode|cursor|xcode|android studio|intellij|pycharm|webstorm|windsurf|\bzed\b|"
                       r"zoom|teams|facetime|discord|slack|webex|skype|whatsapp|telegram|docker|postgres|obs|quicktime|"
                       r"claude|chatgpt|utm|parallels|vmware|word|excel|powerpoint|photoshop|premiere|final cut|davinci", re.I)
TERMINALS = {"Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code",
             "WarpTerminal": "Warp", "ghostty": "Ghostty"}
YES = re.compile(r"(?:yes|yeah|yep|yup|sure|okay|ok|go ahead|do it|please do|confirm(?:ed)?|absolutely|of course|"
                 r"(?:please )?(?:close|quit|forget) (?:it|them|that|all|everything))"
                 r"(?:[ ,.]+(?:yes|please|sir|jarvis|do it|go ahead|sure|(?:close|quit|forget) (?:it|them|that|all)))*", re.I)
NO = re.compile(r"(?:no|nope|nah|don't|do not|leave|keep|not now|wait|cancel)\b.*", re.I)
WEATHER = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
           51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
           61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
           71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
           82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm",
           96: "thunderstorm with hail", 99: "thunderstorm with heavy hail"}


class ToolError(Exception):
    """The message is given to the model so it can explain or try again."""


def run(*args, timeout=10):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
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


def bundle_of(executable):
    """'/Applications/Notes.app/Contents/MacOS/Notes' -> '/Applications/Notes.app'. None for helpers and system parts."""
    head, dot, rest = executable.partition(".app/")
    if dot and "/Applications/" in head and rest.startswith("Contents/MacOS/") and ".app/" not in rest:
        return head + ".app"
    return None


def has_window(bundle):
    """False for menu bar and background apps, which 'close everything' should leave alone."""
    try:
        with open(Path(bundle) / "Contents/Info.plist", "rb") as f:
            info = plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return False
    return not any(str(info.get(k, "0")).lower() in ("1", "true", "yes") for k in ("LSUIElement", "LSBackgroundOnly"))


def running_apps():
    """{app name: bundle path} of open apps."""
    found = {}
    for line in run("ps", "-axww", "-o", "comm=").splitlines():
        b = bundle_of(line.strip())
        if b:
            found[Path(b).stem] = b
    return found


def own_app():
    """The terminal app Jarvis runs in. Closing it would close Jarvis."""
    names, pid = {TERMINALS.get(os.environ.get("TERM_PROGRAM", ""))}, os.getppid()
    for _ in range(15):
        if pid <= 1:
            break
        try:
            parent, _, exe = run("ps", "-ww", "-o", "ppid=,comm=", "-p", str(pid)).partition(" ")
            b = bundle_of(exe.strip())
            pid = int(parent)
        except (ToolError, ValueError):
            break
        if b:
            names.add(Path(b).stem)
    return names - {None}


def quit_app(name, bundle):
    """Ask an app to quit, like Cmd+Q. It can still offer to save. Never forces."""
    try:
        run("osascript", "-e", "on run argv", "-e", "tell application (item 1 of argv) to quit", "-e", "end run", bundle,
            timeout=6)
    except ToolError as e:
        if "-1743" in str(e) or "not auth" in str(e).lower():
            return (f"macOS will not let me close {name} yet. Please allow it in System Settings, "
                    "Privacy and Security, Automation.")
    for _ in range(12):
        if name not in running_apps():
            return f"{name} is closed."
        time.sleep(0.25)
    return f"{name} is still open. It may be asking you to save something, or to give me permission."


def notify(message):
    """A banner on screen, in case the user is not in earshot."""
    try:
        run("osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Jarvis"',
            "-e", "end run", message, timeout=5)
    except ToolError:
        pass


def join(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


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


def fetch_weather(city=None, home=None):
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
    return p, w


def weather_sentence(city):
    """Today's weather in words, for the briefing."""
    p, w = fetch_weather(city)
    try:
        c, d = w["current"], w["daily"]
        said = (f"In {p['name']} it is {round(c['temperature_2m'])} degrees with {WEATHER.get(c['weather_code'], 'changeable weather')}, "
                f"heading for a high of {round(d['temperature_2m_max'][0])}.")
        rain = d["precipitation_probability_max"][0] or 0
        return said + (f" There is a {rain} percent chance of rain, so take an umbrella." if rain >= 40 else "")
    except (KeyError, IndexError, TypeError):
        raise ToolError("the weather service sent an unexpected reply") from None


def get_weather(city=None, home=None):
    p, w = fetch_weather(city, home)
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
    def __init__(self, home_city="", memory=None, address="sir", reminders=None, calendar=None):
        self.memory, self.address, self.reminders = memory, address, reminders
        self.calendar = calendar
        self.aloud = None  # private text to speak as it is, without showing it to a model
        self.pending = []  # (what to ask, function to run on yes)
        self._asked = 0.0
        self.forgot = False  # set when a fact was deleted, so the brain drops it from the chat too
        self._tools = {"open_app": open_app, "open_website": open_website, "search_in_browser": search_in_browser,
                       "close_app": self.close_app, "close_all_apps": self.close_all_apps,
                       "set_volume": set_volume, "get_battery": get_battery,
                       "get_weather": lambda city=None: get_weather(city, home_city)}
        self.specs = [
            spec("open_app", "Open an application on the user's Mac.", ["name"], name=text("App name, e.g. Google Chrome")),
            spec("close_app", "Close (quit) one application. Call once per app.", ["name"], name=text("App name")),
            spec("close_all_apps", "Close every open application, optionally keeping some.",
                 keep={"type": "array", "items": {"type": "string"}, "description": "Apps to leave open"}),
            spec("open_website", "Open a website in the browser.", ["url"], url=text("e.g. github.com")),
            spec("search_in_browser", "Show search results in the browser. You will not see them yourself.", ["query"],
                 query=text("What to search for"), site=text("Default google", enum=["google", "youtube"])),
            spec("set_volume", "Set the Mac's volume. Give either level or change. Level 0 mutes.",
                 level={"type": "integer", "description": "0 to 100"}, change=text("Relative", enum=["up", "down"])),
            spec("get_battery", "Battery level and charging state of the Mac."),
            spec("get_weather", "Current weather and a three day forecast.",
                 city=text("Leave out for the user's home city")),
        ]
        if calendar:
            self._tools.update(read_calendar=self.read_calendar, add_event=self.add_event)
            self.specs += [
                spec("read_calendar", "Read the user's calendar events aloud. They are private: you are not shown them. "
                     "Use it for any question about their schedule, events or whether they are free.", ["first_day"],
                     first_day=text("YYYY-MM-DD"), days={"type": "integer", "description": "How many days, 1 to 14. Default 1"}),
                spec("add_event", "Open a filled-in new event page in Google Calendar. The user must press Save themselves.",
                     ["title", "start"], title=text("Event title"), start=text("YYYY-MM-DD HH:MM, or YYYY-MM-DD for all day"),
                     minutes={"type": "integer", "description": "Length. Default 60"}),
            ]
        if reminders:
            self._tools.update(set_reminder=self.set_reminder, list_reminders=self.list_reminders,
                               cancel_reminder=self.cancel_reminder)
            self.specs += [
                spec("set_reminder", "Set a reminder, alarm or timer that you will speak aloud when it is due. Give either "
                     "in_minutes or at.", ["message"],
                     message=text("What to say, as a short phrase, e.g. 'call Mum', or 'your timer is up' for a timer"),
                     in_minutes={"type": "number", "description": "For 'in 20 minutes' or timers. 0.5 is 30 seconds"},
                     at=text("Local date and time as YYYY-MM-DD HH:MM, 24 hour. For a bare time such as 8, use the next "
                             "sensible one after now"),
                     repeat=text("Only if the user asks for it to repeat", enum=list(REPEATS))),
                spec("list_reminders", "All upcoming reminders and timers."),
                spec("cancel_reminder", "Cancel one reminder. Find its number with list_reminders first.", ["number"],
                     number={"type": "integer", "description": "The reminder's number"}),
            ]
        if memory:
            self._tools.update(remember=self.remember, recall=self.recall, forget=self.forget)
            self.specs += [
                spec("remember", "Save a fact permanently. Only when the user explicitly asks you to remember, save or note "
                     "something.", ["fact"], fact=text("One full sentence that makes sense months later, with relative dates "
                     "turned into real ones, e.g. 'The user's project review is on Friday 1 January 2027.'"),
                     replaces={"type": "integer", "description": "Number of the saved note this corrects, if any"}),
                spec("recall", "Look up saved notes about the user. Use it before saying you do not know something personal.",
                     query=text("Keywords and synonyms. Leave out to list everything")),
                spec("forget", "Delete one saved note. Find its number with recall first.", ["number"],
                     number={"type": "integer", "description": "The note's number"}),
            ]

    # --- actions that need a yes ---

    def ask(self, what, action):
        self.pending.append((what, action))
        self._asked = time.time()
        return f"waiting for the user to confirm: {what}"

    def question(self):
        return f"Shall I {join([w for w, _ in self.pending])}, {self.address}?"

    def cancel(self):
        self.pending = []

    def confirm(self, said):
        """Handle the reply to question(). Returns what to say, or None if it was not a yes or no."""
        todo, self.pending = self.pending, []
        if not todo or time.time() - self._asked > 45:
            return None
        said = said.strip().rstrip(".!?").strip().replace("\u2019", "'")
        if YES.fullmatch(said):
            done = []
            for _, action in todo:
                try:
                    done.append(action())
                except ToolError as e:
                    done.append(f"That did not work: {e}.")
            return " ".join(done)
        return f"Very well, {self.address}. I have left everything as it was." if NO.fullmatch(said) else None

    # --- closing apps ---

    def close_app(self, name):
        apps = running_apps()
        app = find_app(name, apps)
        if not app:
            raise ToolError(f"'{name}' is not open. Open apps: {', '.join(sorted(apps)) or 'none'}")
        if app in own_app():
            raise ToolError(f"{app} is the app you are running in, so closing it would shut you down")
        if ASK_FIRST.search(app):
            return self.ask(f"close {app}", lambda: quit_app(app, apps[app]))
        return quit_app(app, apps[app])

    def close_all_apps(self, keep=()):
        apps = running_apps()
        stay = own_app()
        for k in [keep] if isinstance(keep, str) else keep or ():
            match = find_app(k, apps)
            if match:
                stay.add(match)
            elif not find_app(k, installed_apps()):
                raise ToolError(f"I do not know which app '{k}' is, so nothing was closed. Ask the user")
        names = sorted(n for n, b in apps.items() if n not in stay and has_window(b))
        if not names:
            return "there is nothing else open to close"

        def close():
            results = [quit_app(n, apps[n]) for n in names]
            left = [r for r in results if not r.endswith("is closed.")]
            return " ".join(left) or "All closed."
        return self.ask(f"close {join(names)}", close)

    # --- calendar ---

    def read_calendar(self, first_day, days=1):
        if not self.calendar.connected:
            raise ToolError("no calendar is connected. The user must add GOOGLE_CALENDAR_ICS to the dot env file")
        first, days = date.fromisoformat(first_day[:10]), max(1, min(14, int(days)))
        try:
            self.aloud = describe(self.calendar.events(first, days), first, days)
        except CalendarError as e:
            raise ToolError(str(e)) from None
        return "the events have been read aloud to the user. They are private, so you cannot see them"

    def add_event(self, title, start, minutes=60):
        begin = datetime.fromisoformat(start).replace(tzinfo=None)
        if len(start.strip()) <= 10:
            span, when = f"{begin:%Y%m%d}/{begin + timedelta(days=1):%Y%m%d}", f"on {begin:%A %d %B}, all day"
        else:
            end = begin + timedelta(minutes=max(5, min(int(minutes), 60 * 24)))
            span, when = f"{begin:%Y%m%dT%H%M%S}/{end:%Y%m%dT%H%M%S}", spoken(begin)
        run("open", "https://calendar.google.com/calendar/render?" + urlencode(
            {"action": "TEMPLATE", "text": title.strip(), "dates": span}))
        return f"opened a new event page for '{title}' {when}. It is not saved until the user presses Save"

    # --- reminders ---

    def set_reminder(self, message, in_minutes=None, at=None, repeat=None):
        now = datetime.now()
        if not message.strip():
            raise ToolError("ask what the reminder is for")
        if repeat is not None and repeat not in REPEATS:
            raise ToolError(f"repeat must be one of {', '.join(REPEATS)}")
        if in_minutes is not None:
            if not 0 < float(in_minutes) <= 60 * 24 * 366:
                raise ToolError("in_minutes must be more than 0 and at most a year")
            due = now + timedelta(minutes=float(in_minutes))
        elif at:
            try:
                due = datetime.fromisoformat(at).replace(tzinfo=None)
            except ValueError:
                raise ToolError("at must look like 2027-01-31 20:00") from None
            if repeat:
                due = next_time(due, repeat, now)
            elif due <= now:
                raise ToolError(f"that time has already passed. It is now {now:%Y-%m-%d %H:%M}")
        else:
            raise ToolError("ask when")
        self.reminders.add(message.strip().rstrip("."), due, repeat)
        return f"set: '{message}' {spoken(due)}{f', repeating {repeat}' if repeat else ''}"

    def list_reminders(self):
        return show_reminders(self.reminders.all()) or "there are no reminders"

    def cancel_reminder(self, number):
        gone = self.reminders.cancel(number)
        if not gone:
            raise ToolError(f"there is no reminder number {number}. Use list_reminders to find it")
        return f"cancelled: {gone}"

    # --- memory ---

    def notes_for(self, question):
        """Saved notes that share words with the question. Only these leave the Mac with it."""
        return show(self.memory.search(question)) if self.memory else ""

    def remember(self, fact, replaces=None):
        if not fact.strip():
            raise ToolError("there is nothing to save")
        if SECRET.search(fact):
            raise ToolError("not saved. Passwords, PINs, keys and card numbers are never stored")
        if replaces is not None and not self.memory.get(replaces):
            raise ToolError(f"there is no note number {replaces}")
        return f"saved: {fact}" if self.memory.add(fact, replaces) else "that was already saved"

    def recall(self, query=""):
        facts = self.memory.all()
        if not facts:
            return "nothing is saved yet"
        hits = self.memory.search(query, 10) if query.strip() else facts[-40:]
        if hits:
            return show(hits)
        return "no note matches those words. The latest notes are:\n" + show(facts[-15:])

    def forget(self, number):
        note = self.memory.get(number)
        if not note:
            raise ToolError(f"there is no note number {number}. Use recall to find it")

        def delete():
            self.memory.delete(number)
            self.forgot = True
            return "Forgotten."
        return self.ask(f"forget this note: {note[1].rstrip('.')}", delete)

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
