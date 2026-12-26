"""Reminders and timers that Jarvis speaks aloud. Kept in the same private file as his notes."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

REPEATS = ("daily", "weekdays", "weekly")


def clock(t):
    return f"{t.hour % 12 or 12}{f':{t.minute:02d}' if t.minute else ''} {'AM' if t.hour < 12 else 'PM'}"


def spoken(t, now=None):
    """'today at 8 PM', 'tomorrow at 9:30 AM', 'on Friday 1 January at 7 AM'"""
    now = now or datetime.now()
    days = (t.date() - now.date()).days
    day = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get(days) or f"on {t:%A} {t.day} {t:%B}"
    if t.year != now.year and abs(days) > 1:
        day += f" {t.year}"
    return f"{day} at {clock(t)}"


def next_time(due, repeat, now):
    """The first repeat after now. Missed ones are skipped, not piled up."""
    step = timedelta(days=7 if repeat == "weekly" else 1)
    while due <= now or (repeat == "weekdays" and due.weekday() > 4):
        due += step
    return due


class Reminders:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._db()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, "
                       "due TEXT, repeat TEXT)")
        path.chmod(0o600)
        self._refresh()

    def _db(self):
        return sqlite3.connect(self.path, timeout=5)

    def _refresh(self):
        items = self.all()
        self._next = items[0][2] if items else None  # so that checking many times a second costs nothing

    def all(self):
        """(number, text, due, repeat), soonest first."""
        with closing(self._db()) as db:
            rows = db.execute("SELECT id, text, due, repeat FROM reminders ORDER BY due, id").fetchall()
        return [(i, t, datetime.fromisoformat(d), r) for i, t, d, r in rows]

    def add(self, text, due, repeat=None):
        with closing(self._db()) as db, db:
            db.execute("INSERT INTO reminders (text, due, repeat) VALUES (?, ?, ?)", (text, due.isoformat(), repeat))
        self._refresh()

    def cancel(self, number):
        """Returns the text of the cancelled reminder, or None."""
        found = next((r for r in self.all() if r[0] == number), None)
        if found:
            with closing(self._db()) as db, db:
                db.execute("DELETE FROM reminders WHERE id = ?", (number,))
            self._refresh()
        return found[1] if found else None

    def clear(self):
        with closing(self._db()) as db, db:
            db.execute("DELETE FROM reminders")
        self._refresh()

    def ready(self):
        return self._next is not None and self._next <= datetime.now()

    def take(self):
        """Remove and return the reminders that are due. Repeating ones move to their next time."""
        now = datetime.now()
        due = [r for r in self.all() if r[2] <= now]
        with closing(self._db()) as db, db:
            for number, _, when, repeat in due:
                if repeat:
                    db.execute("UPDATE reminders SET due = ? WHERE id = ?",
                               (next_time(when, repeat, now).isoformat(), number))
                else:
                    db.execute("DELETE FROM reminders WHERE id = ?", (number,))
        self._refresh()
        return due


def show(items):
    return "\n".join(f"#{i}: {text}, {spoken(due)}{f', repeats {repeat}' if repeat else ''}" for i, text, due, repeat in items)
