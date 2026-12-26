"""Read-only calendar, from the private iCal address. Events are read aloud by code and never sent to an AI model."""
import re
import time
from datetime import date, datetime, timedelta

import requests

from .reminders import clock, spoken


class CalendarError(Exception):
    """The message is safe to speak and never contains the secret address."""


def is_day(value):
    return isinstance(value, date) and not isinstance(value, datetime)


def local(value):
    """Any iCal time as local time without a zone."""
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


class Calendar:
    def __init__(self, addresses):
        self._urls = [u.strip() for u in addresses.split(",") if u.strip()]
        self._cache, self._read_at = None, 0.0

    @property
    def connected(self):
        return bool(self._urls)

    def _load(self):
        from icalendar import Calendar as Parsed
        if self._cache is not None and time.time() - self._read_at < 120:
            return self._cache
        out = []
        for url in self._urls:
            if not url.startswith("https://"):
                raise CalendarError("The calendar address in the dot env file does not look right.")
            try:
                r = requests.get(url, timeout=8)
            except requests.RequestException:
                raise CalendarError("I could not reach your calendar.") from None
            if r.status_code != 200:
                raise CalendarError("Your calendar refused the address in the dot env file. It may have been reset.")
            try:
                out.append(Parsed.from_ical(r.content))
            except ValueError:
                raise CalendarError("That address did not return a calendar. Please use the secret address in iCal format.") from None
        self._cache, self._read_at = out, time.time()
        return out

    def events(self, first, days=1):
        """[(start, title, all_day)] in local time, soonest first. Repeating events are worked out."""
        import recurring_ical_events
        begin = datetime.combine(first, datetime.min.time())
        end = begin + timedelta(days=days)
        found = set()
        for cal in self._load():
            # Ask for a day more on each side, because the calendar may use another time zone.
            for e in recurring_ical_events.of(cal, skip_bad_series=True).between(begin - timedelta(days=1), end + timedelta(days=1)):
                if str(e.get("STATUS", "")).upper() == "CANCELLED" or "DTSTART" not in e:
                    continue
                title = " ".join(str(e.get("SUMMARY", "")).split()) or "an event with no title"
                start = e["DTSTART"].dt
                if is_day(start):
                    stop = e["DTEND"].dt if "DTEND" in e else start + timedelta(days=1)
                    day = max(start, first)  # an event that began earlier is still on today
                    if day < end.date() and day < max(stop, start + timedelta(days=1)):
                        found.add((datetime.combine(day, datetime.min.time()), title, True))
                else:
                    start = local(start)
                    if begin <= start < end:
                        found.add((start, title, False))
        return sorted(found, key=lambda x: (x[0], not x[2], x[1]))


def count(n, noun):
    names = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
    return f"{names[n] if n < len(names) else n} {noun}{'' if n == 1 else 's'}"


def describe(events, first, days, now=None):
    """The events as spoken sentences."""
    now = now or datetime.now()
    if days == 1:
        when = re.sub(r" at .*", "", spoken(datetime.combine(first, datetime.min.time()), now))
    else:
        when = f"in the {count(days, 'day')} from {first:%A}"
    if not events:
        return f"Your calendar is clear {when}."
    parts = [f"You have {count(len(events), 'event')} {when}."]
    for start, title, all_day in events[:8]:
        if days == 1:
            at = "All day" if all_day else f"At {clock(start)}"
        else:
            at = f"{start:%A}, all day" if all_day else f"{start:%A} at {clock(start)}"
        parts.append(f"{at}, {title.rstrip('.!?')}.")
    if len(events) > 8:
        parts.append(f"And {len(events) - 8} more.")
    return " ".join(parts)
