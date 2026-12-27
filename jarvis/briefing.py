"""The morning briefing. Written by code, so it is quick, free and private."""
import re
from datetime import datetime, timedelta

from . import tools
from .agenda import CalendarError, count, describe
from .hud import bus
from .reminders import clock

ASKED = re.compile(r"(?:give me |start |what(?:'s| is) )?(?:my |the )?(?:morning |daily |today'?s )?brief(?:ing)?(?: me)?|"
                   r"what(?:'s| is) my day (?:look(?:ing)? )?like(?: today)?|what does my day look like|how(?:'s| is) my day looking", re.I)
MORNING = re.compile(r"(?:very )?good morning|morning", re.I)


def wanted(text, now=None):
    """True for 'brief me' at any time, and for 'good morning' before noon."""
    t = text.strip().rstrip(".!?").strip().replace("\u2019", "'")
    now = now or datetime.now()
    return bool(ASKED.fullmatch(t) or (MORNING.fullmatch(t) and 4 <= now.hour < 12))


def compose(box, opening, city="", now=None):
    """Yield the briefing sentence by sentence, so he starts talking while the rest loads."""
    now = now or datetime.now()
    rows = []

    def show(*row):
        rows.append(list(row))
        bus.emit("focus", type="list", seconds=22, title=f"{now:%A} {now.day} {now:%B}", rows=rows[:9])
    show("Now", clock(now))
    yield opening + " "
    yield f"It is {clock(now)} on {now:%A} {now.day} {now:%B}. "
    if city:
        try:
            sentence = tools.weather_sentence(city)
            show("Weather", sentence.split(" it is ")[-1].split(",")[0])
            yield sentence + " "
        except tools.ToolError:
            yield "I could not get the weather. "
    if box.calendar and box.calendar.connected:
        try:
            today = [e for e in box.calendar.events(now.date()) if e[2] or e[0] >= now - timedelta(minutes=30)]
            for start, title, whole in today[:4]:
                show("All day" if whole else clock(start), title)
            yield describe(today, now.date(), 1, now) + " "
        except CalendarError as e:
            yield str(e) + " "
    if box.reminders:
        due = [r for r in box.reminders.all() if r[2].date() == now.date()]
        if due:
            yield f"You have {count(len(due), 'reminder')} today. "
            for _, text, when, _ in due[:6]:
                show(clock(when), text)
                yield f"At {clock(when)}, {text}. "
    try:
        level = tools.get_battery()
        percent = int(re.match(r"\d+", level)[0])
        if percent <= 30 and "discharging" in level:
            yield f"Your battery is at {percent} percent, so a charger would be wise. "
    except tools.ToolError:
        pass
    yield f"That is everything, {box.address}."
