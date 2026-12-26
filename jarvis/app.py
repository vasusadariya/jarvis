"""The conversation loop: wait for the wake word, listen, think, speak."""
import re
import subprocess
import sys
import time

from .brain import BrainError
from .ears import wait_quiet
from .voice import Speech

SLEEP = re.compile(r"(?:stop|cancel|never ?mind|forget it|go to sleep|that(?:'s| is| will be|'ll be) all|"
                   r"(?:no,? )?thank(?: you|s))(?:,? jarvis)?", re.I)
QUIT = re.compile(r"(?:good ?bye|shut ?down|power off)(?:,? jarvis)?", re.I)


def command(text):
    t = text.strip().rstrip(".!?").strip()
    return "quit" if QUIT.fullmatch(t) else "sleep" if SLEEP.fullmatch(t) else None


def chime():
    if sys.platform == "darwin":
        subprocess.Popen(["afplay", "-v", "0.4", "/System/Library/Sounds/Tink.aiff"])


def safe_reply(brain, text):
    """The brain's answer, with failures turned into something Jarvis can say."""
    try:
        yield from brain.reply(text)
    except BrainError as e:
        yield str(e)


class App:
    def __init__(self, cfg, mic, wake, listener, stt, voice, brain, chime=chime):
        self.ears = cfg["ears"]
        self.address = cfg["you"]["address"]
        self.mic, self.wake, self.listener, self.stt = mic, wake, listener, stt
        self.voice, self.brain, self.chime = voice, brain, chime

    def waiting(self):
        """True when Jarvis has asked a yes or no question."""
        return bool(self.brain.tools and self.brain.tools.pending)

    def say(self, pieces):
        """Speak. Returns (speech, interrupted)."""
        speech = Speech(self.voice, pieces, on_sentence=lambda s: print(f"Jarvis: {s}"))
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

    def conversation(self):
        """From the wake word until silence. Returns False to quit."""
        self.chime()
        wait, retried = 6, False
        while True:
            audio = self.listener.record(self.mic, wait)
            if audio is None:
                print("  [no question heard]")
                return True
            text = self.stt.text(audio)
            if not text:
                print("  [only noise heard]")
                if retried:
                    return True
                retried = True
                continue
            retried = False
            print(f"You:    {text}")
            cmd = command(text)
            if cmd == "quit":
                self.say([f"Goodbye, {self.address}."])
                return False
            if cmd == "sleep":
                if self.waiting():
                    self.brain.tools.cancel()
                self.say(["Very good."])
                return True
            if self.answer(text):
                self.chime()
                wait = 6
                continue
            wait_quiet(self.mic)
            if not self.ears["follow_up"] and not self.waiting():
                return True
            wait = 8 if self.waiting() else self.ears["follow_up"]

    def run(self):
        self.say([f"All systems online, {self.address}."])
        wait_quiet(self.mic)
        while True:
            print('\n(waiting for "Hey Jarvis")')
            self.wake.reset()
            while not self.wake.heard(self.mic.read()):
                pass
            if not self.conversation():
                return
            wait_quiet(self.mic)
