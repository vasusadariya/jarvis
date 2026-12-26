import pytest

from jarvis.memory import Memory
from jarvis.tools import Toolbox


@pytest.fixture
def box(tmp_path):
    return Toolbox(memory=Memory(tmp_path / "d" / "m.db"))


def test_survives_restart_and_is_private(tmp_path):
    p = tmp_path / "m.db"
    Memory(p).add("Mum's birthday is 4 March.")
    assert Memory(p).all()[0][1] == "Mum's birthday is 4 March."
    assert p.stat().st_mode & 0o077 == 0


def test_search(box):
    for t in ("The user's project review is on Friday.", "The user parks in slot B12.", "The user's project uses NestJS."):
        box.memory.add(t)
    assert box.memory.search("when are my reviews?")[0][1].startswith("The user's project review")
    assert box.memory.search("where did I park?")[0][1].endswith("B12.")
    assert box.memory.search("what is the weather") == []


def test_correcting_a_note(box):
    box.call("remember", '{"fact": "Review is on Friday."}')
    assert box.call("remember", '{"fact": "Review is on Friday."}') == "that was already saved"
    assert box.call("remember", '{"fact": "Review is on Monday.", "replaces": 1}').startswith("saved")
    assert [f[1] for f in box.memory.all()] == ["Review is on Monday."]
    assert box.call("remember", '{"fact": "x y", "replaces": 99}').startswith("error")


@pytest.mark.parametrize("fact", ["My password is tiger", "card 4111 1111 1111 1111", "My UPI PIN is 1234", "key gsk_abcdefghijklmnop"])
def test_secrets_are_refused(box, fact):
    import json
    assert "never stored" in box.call("remember", json.dumps({"fact": fact}))
    assert box.memory.all() == []


def test_pin_code_is_fine(box):
    assert box.call("remember", '{"fact": "The hostel pin code is 395007."}').startswith("saved")


def test_recall(box):
    assert box.call("recall", "{}") == "nothing is saved yet"
    box.memory.add("The user likes dosa.")
    assert "dosa" in box.call("recall", "{}") and "dosa" in box.call("recall", '{"query": "breakfast"}')


def test_text_from_tools_does_not_leave_deleted_data(tmp_path):
    p = tmp_path / "m.db"
    m = Memory(p)
    m.add("zebra crossing secretish")
    m.delete(1)
    assert b"zebra" not in p.read_bytes()
