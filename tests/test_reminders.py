import json
from datetime import datetime, timedelta

import pytest

from jarvis.app import announcement
from jarvis.reminders import Reminders, next_time, spoken
from jarvis.tools import Toolbox

NOW = datetime(2026, 12, 26, 21, 40)  # a Saturday


@pytest.fixture
def box(tmp_path):
    return Toolbox(reminders=Reminders(tmp_path / "r.db"))


def call(box, name, **args):
    return box.call(name, json.dumps(args))


def test_spoken():
    assert spoken(datetime(2026, 12, 26, 22, 0), NOW) == "today at 10 PM"
    assert spoken(datetime(2026, 12, 27, 0, 5), NOW) == "tomorrow at 12:05 AM"
    assert spoken(datetime(2027, 1, 1, 12, 0), NOW) == "on Friday 1 January 2027 at 12 PM"


def test_next_time():
    assert next_time(datetime(2026, 12, 20, 9), "daily", NOW) == datetime(2026, 12, 27, 9)
    assert next_time(datetime(2026, 12, 25, 9), "weekdays", NOW) == datetime(2026, 12, 28, 9)
    assert next_time(datetime(2026, 12, 27, 9), "weekdays", NOW) == datetime(2026, 12, 28, 9)
    assert next_time(datetime(2026, 12, 21, 9), "weekly", NOW) == datetime(2026, 12, 28, 9)


def test_set_list_cancel_and_restart(box):
    assert call(box, "set_reminder", message="call Mum.", in_minutes=20).startswith("set: ")
    tomorrow = datetime.now() + timedelta(days=1)
    assert "tomorrow at 8 PM" in call(box, "set_reminder", message="gym", at=f"{tomorrow:%Y-%m-%d} 20:00")
    assert "#1: call Mum" in call(box, "list_reminders")
    assert len(Reminders(box.reminders.path).all()) == 2
    assert call(box, "cancel_reminder", number=1) == "cancelled: call Mum"
    assert [r[1] for r in box.reminders.all()] == ["gym"]


@pytest.mark.parametrize("args", [{"message": "x"}, {"message": " ", "in_minutes": 5}, {"message": "x", "in_minutes": -1},
                                  {"message": "x", "at": "2020-01-01 10:00"}, {"message": "x", "at": "at eight"},
                                  {"message": "x", "in_minutes": 5, "repeat": "hourly"}, {"message": "x", "in_minutes": "soon"}])
def test_bad_reminders(box, args):
    assert call(box, "set_reminder", **args).startswith("error") and box.reminders.all() == []


def test_due_ones_are_taken_once_and_repeats_move_on(box):
    r, past = box.reminders, datetime.now() - timedelta(seconds=5)
    assert not r.ready()
    r.add("once", past)
    r.add("stand up", past, "daily")
    r.add("later", datetime.now() + timedelta(hours=1))
    assert r.ready() and [x[1] for x in r.take()] == ["once", "stand up"]
    assert not r.ready() and [x[1] for x in r.all()] == ["later", "stand up"]


def test_announcement():
    now = datetime.now()
    assert announcement([(1, "call Mum", now, None)], "sir") == "Pardon me, sir. A reminder: call Mum."
    assert announcement([(1, "your timer is up", now, None)], "sir").endswith("Your timer is up.")
    assert "I was not awake then: call Mum." in announcement([(1, "call Mum", now - timedelta(hours=3), None)], "sir")
