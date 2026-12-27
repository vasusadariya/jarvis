from jarvis.app import command
from jarvis.ears import clean
from jarvis.voice import sentences, speakable


def test_sentences_stream():
    assert list(sentences(["Dr. Banner is 3.5 km ", "away. Shall", " I call? Yes."])) == [
        "Dr. Banner is 3.5 km away.", "Shall I call?", "Yes."]


def test_speakable():
    assert speakable("**Hi** see [docs](http://x.y) at https://a.b my_var") == "Hi see docs at the link my_var"


def test_clean():
    assert clean(" Hey, Jarvis. What time is it?") == "What time is it?"
    assert clean("[BLANK_AUDIO]") == ""
    assert clean("Hey Jarvis!") == ""
    assert clean("(buzzing") == ""
    assert clean("the") == ""
    assert clean("Goodbye Goodbye Goodbye Goodbye") == "Goodbye"
    assert clean("Goodbye. Goodbye. Goodbye.") == "Goodbye."
    assert clean("Open Notes and then open Notes again") == "Open Notes and then open Notes again"
    assert clean("What is 11 plus 1?") == "What is 11 plus 1?"
    assert clean("Who is Jarvis?") == "Who is Jarvis?"


def test_commands():
    for said in ("Goodbye, Jarvis.", "Bye Goodbye", "Good bye bye.", "Okay, bye bye", "ok bye", "bye bye jarvis", "Shut down."):
        assert command(said) == "quit", said
    assert command("Say goodbye to my free time") is None and command("Good") is None
    assert command("Thank you.") == "sleep"
    assert command("Never mind") == "sleep"
    assert command("How do I stop a docker container?") is None
