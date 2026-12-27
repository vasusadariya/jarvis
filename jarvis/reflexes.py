"""Everyday requests he understands by himself, so that they happen at once. Anything else goes to an AI model.
A reflex must match the whole sentence: when in doubt, it is left to the model."""
import re
import time
from datetime import datetime

from .reminders import clock

SITES = {"github": "github.com", "youtube": "youtube.com", "you tube": "youtube.com", "gmail": "mail.google.com", "google": "google.com",
         "linkedin": "linkedin.com", "linked in": "linkedin.com", "chatgpt": "chatgpt.com", "chat gpt": "chatgpt.com", "claude": "claude.ai",
         "instagram": "instagram.com", "twitter": "x.com", "reddit": "reddit.com", "stack overflow": "stackoverflow.com", "amazon": "amazon.in",
         "flipkart": "flipkart.com", "netflix": "netflix.com", "whatsapp web": "web.whatsapp.com", "google calendar": "calendar.google.com",
         "google drive": "drive.google.com", "google docs": "docs.google.com", "google maps": "maps.google.com", "leetcode": "leetcode.com",
         "hugging face": "huggingface.co", "vercel": "vercel.com", "notion": "notion.so"}
SEARCHES = "google|youtube|github|amazon|flipkart|wikipedia|reddit|maps|linkedin|images|news"
UNITS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                    "seventeen eighteen nineteen".split())}
UNITS.update({w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)})
UNITS.update(a=1, an=1, hundred=100)
NUM = r"(\d+(?:\.\d+)?|[a-z]+(?:[ -][a-z]+)?)"
SPAN = rf"{NUM} ?(seconds?|secs?|minutes?|mins?|hours?|hrs?)"
POLITE = re.compile(r"^(?:(?:hey|ok|okay|now|so|and|please|jarvis|just|can you|could you|would you|will you|i want you to|i need you to|go ahead and) )+")


class Reflex:
    """calls: tools to run. say: turns their results into speech, or None for the usual wording.
    closed: nothing could sensibly follow, so there is no need to wait and see whether the user goes on."""

    def __init__(self, calls=(), say=None, closed=True):
        self.calls, self.say, self.closed = list(calls), say, closed


def number(word):
    if re.fullmatch(r"\d+(?:\.\d+)?", word):
        return float(word)
    parts = re.split(r"[ -]", word)
    return float(sum(UNITS[p] for p in parts)) if all(p in UNITS for p in parts) else None


def minutes(amount, unit):
    n = number(amount)
    return None if n is None else n * (1 / 60 if unit[0] == "s" else 60 if unit[0] == "h" else 1)


def plain(text):
    t = " ".join(re.sub(r"[^\w\s.,%'/:+-]", " ", text.lower().replace("\u2019", "'")).split()).rstrip("., ")
    t = re.sub(r"(?<=[a-z])\.(?= |$)", "", t)
    t = re.sub(r"^(?:hey|ok|okay|please|jarvis|so|now),|,(?= (?:please|sir|jarvis)$)", "", t).strip()
    t = POLITE.sub("", t + " ").strip()
    return re.sub(r"(?: (?:please|sir|jarvis|for me|now|right now))+$", "", t)


class Reflexes:
    def __init__(self, box, city=""):
        self.box, self.city = box, city
        self._apps, self._apps_at = [], 0.0

    def _app(self, said):
        """An installed app with exactly this name, or one that holds every word of it, such as 'chrome' in 'Google Chrome'."""
        from .tools import find_app, installed_apps
        if time.time() - self._apps_at > 120:
            self._apps, self._apps_at = installed_apps(), time.time()
        said = {"vs code": "visual studio code", "vscode": "visual studio code", "whats app": "whatsapp", "settings": "system settings"}.get(said, said)
        found = find_app(said, self._apps)
        if not found:
            return None
        squash = re.sub(r"\W", "", found).lower()
        return found if squash == re.sub(r"\W", "", said) or set(said.split()) <= set(found.lower().split()) else None

    def _open(self, names):
        """Tool calls that open every one of these, or None if any is unknown."""
        calls = []
        for n in names:
            n = re.sub(r"^(?:the|my|a) | (?:app|application|website|site|tab|in (?:a )?(?:new )?tabs?)$", "", n).strip()
            app = self._app(n)
            if app:
                calls.append(("open_app", {"name": app}))
            elif n in SITES:
                calls.append(("open_website", {"urls": [SITES[n]]}))
            elif re.fullmatch(r"(?:[\w-]+\.)+(?:com|in|org|net|io|dev|ai|co|edu|gov)", n):
                calls.append(("open_website", {"urls": [n]}))
            else:
                return None
        sites = [u for t, a in calls if t == "open_website" for u in a["urls"]]
        return [c for c in calls if c[0] == "open_app"] + ([("open_website", {"urls": sites})] if sites else [])

    def match(self, text):
        if len(text) > 90:
            return None
        listed = plain(text)  # with its commas, which matter only in "open this, that and the other"
        t = listed.replace(",", "")
        have = self.box._tools

        def one(tool, say=None, closed=True, **args):
            return Reflex([(tool, args)], say, closed) if tool in have else None
        # Time and date
        if re.fullmatch(r"(?:(?:what(?:'s| is)|tell me|check) )?(?:the )?(?:current )?time(?: is it)?|what time is it|what(?:'s| is) the time(?: now)?", t):
            return Reflex(say=lambda _: f"It is {clock(datetime.now())}, {self.box.address}.")
        if re.fullmatch(r"(?:(?:what(?:'s| is)|tell me) )?(?:the |today's )?(?:date|day)(?: is it)?(?: today)?|what (?:day|date) is (?:it|today)(?: today)?", t):
            now = datetime.now()
            return Reflex(say=lambda _: f"{now:%A}, {now.day} {now:%B}, {self.box.address}.")
        # Opening and closing
        m = re.fullmatch(r"(?:open(?: up)?|launch|bring up) (.+)", listed)
        if m:
            calls = self._open([n for n in re.split(r",? and |, ?| then ", m[1]) if n])
            if calls:
                return Reflex(calls, closed=False)
        if re.fullmatch(r"(?:close|quit) (?:all(?: the)?(?: my)?(?: open)? apps?|everything|all)", t):
            return one("close_all_apps")
        if re.fullmatch(r"close (?:this|the|the current|current|that) (?:tab|page)|close tab", t):
            return one("browser", action="close")
        m = re.fullmatch(r"(?:close|quit|exit) (?:the )?(.+?)(?: app)?", t)
        if m and "tab" not in m[1]:
            app = self._app(m[1])
            return one("close_app", closed=False, name=app) if app else None
        # Sound
        m = re.fullmatch(rf"(?:(?:set|turn|change|put) )?(?:the )?(?:volume|sound)(?: up| down)?(?: level)?(?: to| at)? {NUM}(?: ?%| percent)?", t)
        if m and number(m[1]) is not None:
            return one("set_volume", level=int(number(m[1])))
        if re.fullmatch(r"(?:make it |a (?:bit|little) )?louder|(?:turn |the )*(?:volume|sound|it) up|(?:increase|raise) (?:the )?(?:volume|sound)|turn up (?:the )?(?:volume|sound)", t):
            return one("set_volume", change="up")
        if re.fullmatch(r"(?:make it |a (?:bit|little) )?(?:quieter|softer)|(?:turn |the )*(?:volume|sound|it) down|(?:decrease|lower|reduce) (?:the )?(?:volume|sound)|turn down (?:the )?(?:volume|sound)", t):
            return one("set_volume", change="down")
        if re.fullmatch(r"mute(?: it| the (?:sound|volume|mac))?", t):
            return one("set_volume", level=0)
        if re.fullmatch(r"unmute(?: it| the (?:sound|volume|mac))?", t):
            return one("set_volume", level=40)
        # Battery and weather
        if re.fullmatch(r"(?:(?:what(?:'s| is)|check|tell me|how(?:'s| is)) )?(?:the |my )?battery(?: (?:level|status|percentage|percent|life))?|how much battery(?: (?:is left|do i have(?: left)?|is there))?", t):
            return one("get_battery", say=lambda o: "The battery is at " + o[0].replace(", discharging", "").replace(", charging", " and charging").replace(", charged", " and fully charged") + f", {self.box.address}.")
        if self.city:
            day = r"(today|tomorrow|now|right now|outside|this (?:morning|afternoon|evening))"
            m = re.fullmatch(rf"(?:(?:what(?:'s| is)|how(?:'s| is)|check|tell me) )?(?:the )?weather(?: like)?(?: (?:for )?{day})?", t)
            if m:
                return Reflex(say=lambda _: self._weather(m[1] == "tomorrow", False))
            m = re.fullmatch(rf"(?:will it|is it going to|does it look like) rain(?: {day})?|do i need an umbrella(?: {day})?", t)
            if m:
                return Reflex(say=lambda _: self._weather("tomorrow" in (m[1] or m[2] or ""), True))
        # The browser
        m = re.fullmatch(r"(go )?(back|forward)|(?:scroll )(down|up)(?: a (?:bit|little))?|(?:go|scroll) to (?:the )?(top|bottom)|(reload|refresh)(?: (?:the|this) page| it)?|"
                         r"(?:pause|play|resume)(?: (?:the|this|it))?(?: (video|music|song))?", t)
        if m and (m[1] or not m[2]):
            action = m[2] or (m[3] and f"scroll_{m[3]}") or m[4] or (m[5] and "reload") or "play_pause"
            return one("browser", action=action)
        m = re.fullmatch(rf"search (?:on )?({SEARCHES}) for (.+)|search for (.+?)(?: on ({SEARCHES}))?|google (.+)", t)
        if m and "tell me" not in t:
            return one("search_in_browser", closed=False, query=m[2] or m[3] or m[5], site=m[1] or m[4] or "google")
        # Timers and simple reminders
        if re.search(r"half an? hour", t):
            t = re.sub(r"half an? hour", "30 minutes", t)
        m = re.fullmatch(rf"(?:(?:set|start|give me|create) )?(?:a )?(?:timer )?(?:(?:for|of) )?{SPAN}(?: timer)?", t)
        if m and "timer" in t:
            n = minutes(m[1], m[2])
            return one("set_reminder", message="your timer is up", in_minutes=n) if n else None
        m = re.fullmatch(rf"remind me in {SPAN} (?:to|that|about) (.+)", t)
        if m:
            n = minutes(m[1], m[2])
            return one("set_reminder", closed=False, message=m[3], in_minutes=n) if n else None
        m = re.fullmatch(rf"remind me (?:to|that|about) (.+) in {SPAN}", t)
        if m:
            n = minutes(m[2], m[3])
            return one("set_reminder", message=m[1], in_minutes=n) if n else None
        if self.box.reminders and re.fullmatch(r"(?:what(?:'s| are)|list|read|show(?: me)?|tell me|do i have) (?:all )?(?:my |any |the )?(?:reminders?|timers?)", t):
            return Reflex(say=lambda _: self._reminders())
        # Himself
        m = re.fullmatch(rf"(?:don't|do not) (?:disturb|interrupt|bother) me(?: for (?:the next )?{SPAN})?|(?:stay|be|keep) quiet(?: for (?:the next )?{SPAN})?", t)
        if m:
            n = minutes(m[1] or m[3] or "60", m[2] or m[4] or "minutes")
            return one("stay_quiet", minutes=n) if n else None
        m = re.fullmatch(r"(hide|show|open) (?:your|the) (?:display|screen|interface|hud)|(hide) yourself", t)
        if m:
            return one("display", action="hide" if "hide" in (m[1], m[2]) else "show")
        if re.fullmatch(r"(?:open|show(?: me)?) (?:the|that|your|my) (?:research )?report", t):
            return one("research_task", action="open")
        if re.fullmatch(r"(?:cancel|stop) (?:the|that|your|my|all) research", t):
            return one("research_task", action="cancel")
        return None

    def _weather(self, tomorrow, rain):
        from . import tools
        p, w = tools.fetch_weather(self.city)
        tools.show_weather(p, w)
        try:
            c, d, i = w["current"], w["daily"], int(tomorrow)
            chance, sky = d["precipitation_probability_max"][i] or 0, tools.WEATHER.get(d["weather_code"][i], "changeable weather")
            low, high, sir = round(d["temperature_2m_min"][i]), round(d["temperature_2m_max"][i]), self.box.address
        except (KeyError, IndexError, TypeError):
            raise tools.ToolError("the weather service sent an unexpected reply") from None
        day = "tomorrow" if tomorrow else "today"
        if rain:
            likely = "Quite likely" if chance >= 60 else "Possibly" if chance >= 30 else "Unlikely" if chance >= 10 else "No"
            return f"{likely}, {sir}. The chance of rain {day} is {chance} percent." + (" I would take an umbrella." if chance >= 50 else "")
        if tomorrow:
            return f"Tomorrow in {p['name']}, {sky}, between {low} and {high} degrees, with a {chance} percent chance of rain."
        return (f"It is {round(c['temperature_2m'])} degrees in {p['name']} with {tools.WEATHER.get(c['weather_code'], sky)}, {sir}. "
                f"The high today is {high}" + (f", with a {chance} percent chance of rain." if chance >= 20 else "."))

    def _reminders(self):
        from .agenda import count
        from .reminders import spoken
        items = self.box.reminders.all()
        if not items:
            return f"There are none, {self.box.address}."
        return f"You have {count(len(items), 'reminder')}. " + " ".join(f"{text[0].upper()}{text[1:]}, {spoken(due)}." for _, text, due, _ in items[:5])
