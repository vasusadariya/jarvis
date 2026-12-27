import pytest

from jarvis.banter import Banter
from jarvis.ears import addressed


@pytest.mark.parametrize("raw,for_him,text", [
    ("Wake up, Jarvis.", True, "Wake up."), ("Are you there, Jarvis?", True, "Are you there?"),
    ("Hey Jarvis, open notes.", True, "open notes."), ("Jarvis.", True, ""), ("Bye, Jarvis.", True, "goodbye"), ("Hello Jarvis", True, "Hello"),
    ("Good morning, Jarvis. Will it rain?", True, "Good morning. Will it rain?"),
    ("Travis, close Chrome", True, "close Chrome"), ("I built Jarvis yesterday.", False, ""),
    ("This is Jarvis.", False, ""), ("Let me tell you about Jarvis.", False, ""), ("Open the door.", False, ""),
    ("Jarvis's code is on GitHub.", False, "")])
def test_addressed(raw, for_him, text):
    assert addressed(raw) == (for_him, text)


def test_lines():
    b = Banter("sir")
    for said in ("Wake up.", "Are you there?", "hey, are you there", "I\u2019m home", "Hey there", "Hi", "who are you", "how are you"):
        assert b.reply(said), said
    assert "Jarvis" in b.reply("Who are you?")
    for said in ("Are you there when I need the report?", "Open notes", "yes", "no", "Wake me up at seven", "What is up with my code?"):
        assert b.reply(said) is None, said


def test_every_line_is_clean_and_not_repeated_at_once():
    b = Banter("boss")
    for entry in b._data["line"] + [v for k, v in b._data.items() if k != "line"]:
        for _ in range(8):
            assert "{" not in b._pick(tuple(entry["say"]))
    a = [b.reply("wake up") for _ in range(20)]
    assert all(x != y for x, y in zip(a, a[1:]))


def test_lines_are_ready_to_speak():
    lines = Banter("sir").lines()
    assert "For you, sir, always." in lines and not any("{" in s for s in lines)
