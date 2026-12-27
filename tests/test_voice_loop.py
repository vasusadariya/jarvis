"""Whole loop with the real speech models and synthetic audio in place of the microphone."""
import time

import numpy as np
import pytest

from jarvis.app import App
from jarvis.banter import Banter
from jarvis.config import MODELS, load
from jarvis.ears import FRAME, RATE, Listener, Transcriber, WakeWord
from jarvis.voice import NeuralVoice, sentences

pytestmark = pytest.mark.skipif(not (MODELS / "hey_jarvis_v0.1.onnx").exists(), reason="models not downloaded")


class Done(Exception):
    pass


class FakeMic:
    """Plays queued speech, then silence. `inject` lets a test speak later."""

    def __init__(self, audio):
        self.audio, self.silent = audio, 0

    def inject(self, audio):
        self.audio = audio

    def read(self):
        if len(self.audio) >= FRAME:
            f, self.audio, self.silent = self.audio[:FRAME], self.audio[FRAME:], 0
            return f
        self.silent += 1
        if self.silent > 400:
            raise Done
        time.sleep(0.001)
        return np.random.randint(-20, 20, FRAME).astype(np.int16)

    def flush(self):
        pass


class SilentVoice:
    def __init__(self, on_play=None):
        self.said, self.stopped, self.on_play = [], False, on_play

    def prepare(self, text):
        return text

    def play(self, text, stop):
        self.said.append(text)
        if self.on_play:
            self.on_play(text)
        self.stopped = stop.wait(8 if "long story" in text else 0.01) or self.stopped


class FakeBrain:
    def __init__(self, answer):
        self.answer, self.asked, self.memory, self.tools = answer, [], [], None

    def reply(self, text):
        self.asked.append(text)
        yield self.answer

    def note_reminder(self, said):
        self.memory.append(("reminder", said))

    def remember(self, q, a):
        self.memory.append((q, a))


@pytest.fixture(scope="module")
def speech():
    tts = NeuralVoice("piper", 1.0)

    def make(*texts, gap=0.3):
        parts = [np.zeros(RATE, np.float32)]
        for t in texts:
            a, r = tts.prepare(t)
            n = int(len(a) * RATE / r)
            parts += [np.interp(np.arange(n) * r / RATE, np.arange(len(a)), a), np.zeros(int(gap * RATE))]
        return (np.concatenate(parts) * 20000).astype(np.int16)
    return make


@pytest.fixture(scope="module")
def parts():
    return WakeWord(0.5), Listener(0.8), Transcriber("base.en")


def run(mic, parts, voice, brain, banter=None, reminders=None):
    wake, listener, stt = parts
    app = App(load(), mic, wake, listener, stt, voice, brain, banter or Banter("sir"), chime=lambda: None, reminders=reminders)
    try:
        app.run()
    except Done:
        pass


def test_question_and_answer(speech, parts):
    mic, voice, brain = FakeMic(speech("Hey Jarvis.", "What is the capital of France?")), SilentVoice(), FakeBrain("Paris, sir.")
    run(mic, parts, voice, brain)
    assert len(brain.asked) == 1 and "capital of france" in brain.asked[0].lower()
    assert "Paris, sir." in voice.said


def test_ignores_speech_without_wake_word(speech, parts):
    brain = FakeBrain("no")
    run(FakeMic(speech("What is the capital of France? I would like to know about the weather.")), parts, SilentVoice(), brain)
    assert brain.asked == []


def test_interrupt(speech, parts):
    mic = FakeMic(speech("Hey Jarvis.", "Tell me a story."))
    cut = speech("Hey Jarvis.", "Goodbye.")
    voice = SilentVoice(lambda t: mic.inject(cut) if "long story" in t else None)
    run(mic, parts, voice, FakeBrain("This is a long story. It never ends."))
    assert voice.stopped
    assert voice.said[-1] in {s for t in Banter("sir")._data["goodbye"]["say"] for s in sentences([t.replace("{address}", "sir")])}
    assert "It never ends." not in voice.said


def test_two_recordings_keep_their_first_word(speech, parts):
    """The lead-in must be cut from the right place on the second recording too."""
    _, listener, stt = parts
    for q in ("What is the capital of France?", "How is the weather today?"):
        assert stt.text(listener.record(FakeMic(speech(q)), 6)).lower().startswith(q.lower()[:12])


class Named(Banter):
    """Says which set of lines was used, so the test need not know the lines."""

    def special(self, name):
        return f"<{name}>"

    def reply(self, text):
        return "<line>" if super().reply(text) else None


@pytest.mark.parametrize("said", ["Wake up, Jarvis.", "Are you there, Jarvis?", "Jarvis, how are you?", "Good evening, Jarvis."])
def test_live_lines_without_hey(speech, parts, said):
    voice, brain = SilentVoice(), FakeBrain("no")
    run(FakeMic(speech(said)), parts, voice, brain, Named("sir"))
    assert "<line>" in voice.said and brain.asked == []


def test_request_with_name_in_one_breath(speech, parts):
    for said in ("Jarvis, what is the capital of France?", "What is the capital of France, Jarvis?"):
        brain = FakeBrain("Paris.")
        run(FakeMic(speech(said)), parts, SilentVoice(), brain, Named("sir"))
        assert len(brain.asked) == 1 and "capital of france" in brain.asked[0].lower(), said
        assert "jarvis" not in brain.asked[0].lower()


def test_name_alone_gets_a_reply(speech, parts):
    voice = SilentVoice()
    run(FakeMic(speech("Jarvis?")), parts, voice, FakeBrain("no"), Named("sir"))
    assert "<called>" in voice.said


def test_long_background_talk_is_ignored_and_he_still_wakes(speech, parts, capsys):
    voice, brain = SilentVoice(), FakeBrain("no")
    talk = ["The match starts at seven.", "We should order some food tonight.", "I finished the report yesterday."] * 3
    run(FakeMic(speech(*talk, "Are you there, Jarvis?", gap=1.2)), parts, voice, brain, Named("sir"))
    assert voice.said.count("<line>") == 1 and brain.asked == []
    assert "report" not in capsys.readouterr().out  # overheard talk is never shown


def test_reminder_is_spoken_and_can_be_answered(speech, parts, tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    from jarvis import app
    from jarvis.reminders import Reminders
    shown = []
    monkeypatch.setattr(app, "notify", shown.append)
    r = Reminders(tmp_path / "r.db")
    r.add("call Mum", datetime.now() + timedelta(seconds=0.2))
    mic, brain = FakeMic(speech("The match starts at seven.")), FakeBrain("Done.")
    again = speech("Remind me again in ten minutes.")
    voice = SilentVoice(lambda t: mic.inject(again) if "call Mum" in t else None)
    run(mic, parts, voice, brain, Named("sir"), r)
    assert "A reminder: call Mum." in voice.said and len(shown) == 1 and r.all() == []
    assert len(brain.asked) == 1 and "again in" in brain.asked[0].lower()


def test_rehearsed_lines_are_reused():
    voice = NeuralVoice("piper", 1.0)
    voice.engine = "kokoro"  # rehearsal is only for the slower voices
    voice.rehearse(["Yes, sir. I am here."])
    for _ in range(200):
        if len(voice._ready) == 2:
            break
        time.sleep(0.05)
    voice._tts = None  # anything not rehearsed would now fail
    clip, rate = voice.prepare("I am here.")
    assert len(clip) > rate / 4 and abs(clip).max() <= 1


def test_research_is_announced_and_quitting_warns_once(speech, parts, tmp_path, monkeypatch):
    from jarvis import app

    class Tasks:
        busy, results = [], [{"topic": "laptops", "spoken": "Buy the Acme.", "points": [["Best", "Acme"]], "ok": True}]

        def ready(self):
            return bool(self.results)

        def take(self):
            out, self.results = self.results, []
            return out

        def running(self):
            return self.busy
    monkeypatch.setattr(app, "notify", lambda t: None)
    tasks, brain, voice = Tasks(), FakeBrain("x"), SilentVoice()
    wake, listener, stt = parts
    a = App(load(), FakeMic(speech("The match starts at seven.")), wake, listener, stt, voice, brain, Named("sir"), chime=lambda: None, tasks=tasks)
    try:
        a.run()
    except Done:
        pass
    assert "Buy the Acme." in voice.said and "laptops" in brain.memory[0][1]
    tasks.busy, voice = [("phones", 1, 5)], SilentVoice()
    # The second goodbye comes only after he has finished speaking: words said over him are ignored on purpose.
    mic, second = FakeMic(speech("Jarvis, goodbye.", gap=1.3)), speech("Goodbye.", gap=1.3)
    monkeypatch.setattr(app, "wait_quiet", lambda m: m.inject(second) if "I am still researching phones, sir." in voice.said else None)
    a = App(load(), mic, wake, listener, stt, voice, brain, Named("sir"), chime=lambda: None, tasks=tasks)
    a.run()
    assert "I am still researching phones, sir." in voice.said and voice.said[-1] == "<goodbye>"
