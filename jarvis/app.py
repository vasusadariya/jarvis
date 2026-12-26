"""The conversation loop: wait for the wake word, listen, think, speak."""
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

from . import briefing
from .brain import BrainError
from .ears import RATE, addressed, clean, wait_quiet
from .hud import bus
from .reminders import spoken
from .tools import notify
from .voice import Speech

LONGEST_CALL = 15 * RATE  # longer speech is a conversation or a video, not a request

SLEEP = re.compile(r"(?:stop|cancel|never ?mind|forget it|go to sleep|that(?:'s| is| will be|'ll be) all|"
                   r"(?:no,? )?thank(?: you|s))(?:,? jarvis)?", re.I)
QUIT = re.compile(r"(?:good ?bye|shut ?down|power off)(?:,? jarvis)?", re.I)


def command(text):
    t = text.strip().rstrip(".!?").strip()
    return "quit" if QUIT.fullmatch(t) else "sleep" if SLEEP.fullmatch(t) else None


def closing_line(text):
    """Which set of lines ends the chat: a thank you deserves a different one."""
    return "thanks" if "thank" in text.lower() else "dismiss"


def chime():
    if sys.platform == "darwin":
        subprocess.Popen(["afplay", "-v", "0.4", "/System/Library/Sounds/Tink.aiff"])


def announcement(items, address):
    """What to say for the reminders that are due, admitting it when they are late."""
    parts = []
    for _, text, due, _ in items:
        late = datetime.now() - due > timedelta(minutes=2)
        parts.append(f"You asked me to remind you {spoken(due)}, and I was not awake then: {text}." if late
                     else f"A reminder: {text}." if "timer" not in text.lower() else f"{text[0].upper()}{text[1:]}.")
    return f"Pardon me, {address}. " + " ".join(parts)


def safe_reply(brain, text):
    """The brain's answer, with failures turned into something Jarvis can say."""
    try:
        yield from brain.reply(text)
    except BrainError as e:
        yield str(e)


class App:
    def __init__(self, cfg, mic, wake, listener, stt, voice, brain, banter, chime=chime, reminders=None):
        self.ears = cfg["ears"]
        self.address, self.city = cfg["you"]["address"], cfg["you"].get("city", "")
        self.mic, self.wake, self.listener, self.stt = mic, wake, listener, stt
        self.voice, self.brain, self.chime = voice, brain, chime
        self.banter, self.reminders = banter, reminders

    def waiting(self):
        """True when Jarvis has asked a yes or no question."""
        return bool(self.brain.tools and self.brain.tools.pending)

    @staticmethod
    def show(sentence):
        print(f"Jarvis: {sentence}")
        bus.emit("state", value="speaking")
        bus.emit("jarvis", text=sentence)

    def say(self, pieces):
        """Speak. Returns (speech, interrupted)."""
        speech = Speech(self.voice, pieces, on_sentence=self.show)
        interrupted = False
        while speech.talking:
            frame = self.mic.read()  # keep draining the mic, even with interrupting off
            if self.ears["interrupt"] and self.wake.heard(frame):
                speech.stop()
                interrupted = True
                break
        if speech.error:
            print(f"  [speech problem: {speech.error}]")
        return speech, interrupted

    def answer(self, text):
        bus.emit("state", value="thinking")
        t0, first = time.time(), []

        def timed():
            for p in safe_reply(self.brain, text):
                if not first:
                    first.append(time.time() - t0)
                yield p

        speech, interrupted = self.say(timed())
        self.brain.remember(text, " ".join(speech.spoken))
        if first:
            print(f"  [{getattr(self.brain, 'last', 'model')} began answering after {first[0]:.1f}s]")
        return interrupted

    def woken(self):
        self.chime()
        bus.emit("state", value="listening")

    def due(self):
        return bool(self.reminders and self.reminders.ready())

    def announce(self):
        """Speak the reminders that are due and take a reply, such as 'again in ten minutes'. Returns False to quit."""
        said = announcement(self.reminders.take(), self.address)
        self.chime()
        notify(said)
        self.say([said])
        self.brain.note_reminder(said)
        wait_quiet(self.mic)
        text = self.hear(8)
        return self.conversation(text) if text else True

    def wait_for_call(self):
        """Listen until someone talks to Jarvis. Returns what they said, "" if it was only his name,
        or None if a reminder is due.
        Speech that is not for him is dropped here: never printed, saved or sent anywhere."""
        bus.emit("state", value="standby")
        self.wake.reset()
        if not self.ears.get("always_listen", True):
            while not self.wake.heard(self.mic.read()):
                if self.due():
                    return None
            self.woken()
            return ""
        while True:
            audio, woke = self.listener.overhear(self.mic, self.wake, self.woken, self.due)
            if audio is None:
                return "" if woke else None
            if not woke and len(audio) > LONGEST_CALL:
                continue
            raw = self.stt.raw(audio)
            for_him, text = addressed(raw)
            if for_him:
                return text
            if woke:
                text = clean(raw)
                # A few odd words are most likely "Hey Jarvis" itself, misheard.
                return text if len(text.split()) > 3 else ""

    def hear(self, wait):
        """The next sentence, or None after `wait` seconds of silence."""
        bus.emit("state", value="listening")
        for _ in range(2):
            audio = self.listener.record(self.mic, wait)
            if audio is None:
                return None
            text = self.stt.text(audio)
            if text:
                return text
            print("  [only noise heard]")
        return None

    def conversation(self, text):
        """From being called until silence. Returns False to quit."""
        if not text:
            text = self.hear(1.5)
            if text is None:
                self.say([self.banter.special("called")])
                wait_quiet(self.mic)
                text = self.hear(6)
        while text is not None:
            print(f"You:    {text}")
            bus.emit("user", text=text)
            cmd = command(text)
            if cmd == "quit":
                self.say([self.banter.special("goodbye")])
                return False
            if cmd == "sleep":
                if self.waiting():
                    self.brain.tools.cancel()
                self.say([self.banter.special(closing_line(text))])
                return True
            line = None if self.waiting() else self.banter.reply(text)
            if self.brain.tools and not self.waiting() and briefing.wanted(text):
                opening = line or f"Your briefing, {self.address}."
                interrupted = self.say(briefing.compose(self.brain.tools, opening, self.city))[1]
            else:
                interrupted = self.say([line])[1] if line else self.answer(text)
            if interrupted:
                self.chime()
                text = self.hear(6)
                continue
            wait_quiet(self.mic)
            if not self.ears["follow_up"] and not self.waiting():
                return True
            text = self.hear(8 if self.waiting() else self.ears["follow_up"])
        return True

    def run(self):
        self.say([self.banter.special("startup")])
        wait_quiet(self.mic)
        while True:
            print("\n(listening: say \"Jarvis\" and anything you like)")
            call = self.wait_for_call()
            if not (self.announce() if call is None else self.conversation(call)):
                return
            wait_quiet(self.mic)
