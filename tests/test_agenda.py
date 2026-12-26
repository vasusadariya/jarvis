import json
from datetime import date, datetime, timedelta

import pytest

from jarvis import agenda, briefing, tools
from jarvis.agenda import Calendar, CalendarError, describe
from jarvis.reminders import Reminders
from jarvis.tools import Toolbox

ICS = b"""BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:-//Google Inc//Google Calendar 70.9054//EN\r
BEGIN:VEVENT\r
UID:1\r
DTSTART:20261228T043000Z\r
DTEND:20261228T053000Z\r
SUMMARY:Project review\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:2\r
DTSTART;TZID=Asia/Kolkata:20261201T180000\r
DTEND;TZID=Asia/Kolkata:20261201T190000\r
RRULE:FREQ=DAILY\r
EXDATE;TZID=Asia/Kolkata:20261229T180000\r
SUMMARY:Gym\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:3\r
DTSTART;VALUE=DATE:20261227\r
DTEND;VALUE=DATE:20261229\r
SUMMARY:College fest\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:4\r
DTSTART:20261228T100000Z\r
DTEND:20261228T110000Z\r
STATUS:CANCELLED\r
SUMMARY:Cancelled call\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:5\r
DTSTART:20261228T190000Z\r
DTEND:20261228T200000Z\r
SUMMARY:After midnight\r
END:VEVENT\r
END:VCALENDAR\r
"""
MONDAY = date(2026, 12, 28)


@pytest.fixture
def india(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def cal(monkeypatch, india):
    class R:
        status_code, content = 200, ICS
    monkeypatch.setattr(agenda.requests, "get", lambda url, timeout: R)
    return Calendar("https://calendar.google.com/x/basic.ics")


def test_one_day(cal):
    assert [(f"{t:%H:%M}", n, a) for t, n, a in cal.events(MONDAY)] == [
        ("00:00", "College fest", True), ("10:00", "Project review", False), ("18:00", "Gym", False)]


def test_other_days(cal):
    assert [n for _, n, _ in cal.events(date(2026, 12, 29))] == ["After midnight"]  # gym skipped, fest over
    assert [n for _, n, _ in cal.events(date(2026, 12, 30))] == ["Gym"]
    assert len(cal.events(MONDAY, 3)) == 5


def test_describe(cal):
    now = datetime(2026, 12, 27, 9)
    assert describe(cal.events(MONDAY), MONDAY, 1, now) == (
        "You have three events tomorrow. All day, College fest. At 10 AM, Project review. At 6 PM, Gym.")
    assert describe([], MONDAY, 1, now) == "Your calendar is clear tomorrow."
    assert "Wednesday at 6 PM, Gym." in describe(cal.events(MONDAY, 3), MONDAY, 3, now)


def test_errors_never_show_the_address(monkeypatch):
    def boom(url, timeout):
        raise agenda.requests.ConnectionError(url)
    monkeypatch.setattr(agenda.requests, "get", boom)
    with pytest.raises(CalendarError) as e:
        Calendar("https://x/private-SECRET/basic.ics").events(MONDAY)
    assert "SECRET" not in str(e.value)

    class Page:
        status_code, content = 200, b"<html>sign in</html>"
    monkeypatch.setattr(agenda.requests, "get", lambda url, timeout: Page)
    with pytest.raises(CalendarError, match="iCal"):
        Calendar("https://x/private-SECRET/basic.ics").events(MONDAY)


def test_tools(monkeypatch, cal):
    opened = []
    monkeypatch.setattr(tools, "run", lambda *a, **k: opened.append(a) or "")
    t = Toolbox(calendar=cal)
    assert "Project" not in t.call("read_calendar", '{"first_day": "2026-12-28"}') and "Project review" in t.aloud
    out = t.call("add_event", json.dumps({"title": "Review & demo", "start": "2027-01-01 15:00"}))
    assert "not saved" in out and "text=Review+%26+demo&dates=20270101T150000%2F20270101T160000" in opened[-1][1]
    assert "20270101%2F20270102" in (t.call("add_event", '{"title": "x", "start": "2027-01-01"}'), opened[-1][1])[1]
    assert t.call("read_calendar", '{"first_day": "Friday"}').startswith("error")
    assert "GOOGLE_CALENDAR_ICS" in Toolbox(calendar=Calendar("")).call("read_calendar", '{"first_day": "2026-12-28"}')


@pytest.mark.parametrize("said,hour,want", [("Good morning.", 8, True), ("Good morning", 20, False), ("Brief me.", 20, True),
                                            ("What's my day like?", 9, True), ("Give me my morning briefing", 9, True),
                                            ("Good morning. Open Notes.", 8, False), ("Write a brief email", 9, False)])
def test_when_to_brief(said, hour, want):
    assert briefing.wanted(said, datetime(2026, 12, 28, hour)) is want


def test_briefing(monkeypatch, cal, tmp_path):
    now = datetime(2026, 12, 28, 8, 15)
    monkeypatch.setattr(tools, "get_battery", lambda: "22 percent, discharging")
    monkeypatch.setattr(tools, "fetch_weather", lambda c, h=None: ({"name": c}, {
        "current": {"temperature_2m": 19.4, "weather_code": 0}, "daily": {"temperature_2m_max": [30.6], "precipitation_probability_max": [60]}}))
    r = Reminders(tmp_path / "r.db")
    r.add("call Mum", now + timedelta(hours=12))
    r.add("next week", now + timedelta(days=7))
    said = "".join(briefing.compose(Toolbox(calendar=cal, reminders=r), "Good morning, sir.", "Surat", now))
    print(said)
    for part in ("Good morning, sir. It is 8:15 AM on Monday 28 December.", "In Surat it is 19 degrees with clear sky, heading for a high of 31.",
                 "60 percent chance of rain", "You have three events today.", "one reminder today. At 8:15 PM, call Mum.", "22 percent"):
        assert part in said, part
    assert "next week" not in said


def test_briefing_survives_failures(monkeypatch):
    def down(*a, **k):
        raise tools.ToolError("down")
    monkeypatch.setattr(tools, "fetch_weather", down)
    monkeypatch.setattr(tools, "get_battery", down)
    said = "".join(briefing.compose(Toolbox(), "Hello.", "Surat"))
    assert "could not get the weather" in said and "everything" in said
