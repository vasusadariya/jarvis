"""The morning briefing. Written by code, so it is quick, free and private."""
import re
from datetime import datetime, timedelta

from . import tools
from .agenda import CalendarError, count, describe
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
    yield opening + " "
    yield f"It is {clock(now)} on {now:%A} {now.day} {now:%B}. "
    if city:
        try:
            yield tools.weather_sentence(city) + " "
        except tools.ToolError:
            yield "I could not get the weather. "
    if box.calendar and box.calendar.connected:
        try:
            today = [e for e in box.calendar.events(now.date()) if e[2] or e[0] >= now - timedelta(minutes=30)]
            yield describe(today, now.date(), 1, now) + " "
        except CalendarError as e:
            yield str(e) + " "
    if box.reminders:
        due = [r for r in box.reminders.all() if r[2].date() == now.date()]
        if due:
            yield f"You have {count(len(due), 'reminder')} today. "
            for _, text, when, _ in due[:6]:
                yield f"At {clock(when)}, {text}. "
    try:
        level = tools.get_battery()
        percent = int(re.match(r"\d+", level)[0])
        if percent <= 30 and "discharging" in level:
            yield f"Your battery is at {percent} percent, so a charger would be wise. "
    except tools.ToolError:
        pass
    yield f"That is everything, {box.address}. Go and be magnificent."
