"""The conversation loop: wait for the wake word, listen, think, speak."""
import queue
import random
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

from . import briefing
from .brain import BrainError
from .ears import RATE, addressed, clean, wait_quiet
from . import research
from .hud import bus
from .reminders import spoken
from .tools import notify
from .voice import Speech
from .watch import show_alert

LONGEST_CALL = 15 * RATE  # longer speech is a conversation or a video, not a request

# Said at once while slower work goes on, so there is never dead air.
WORKING = {"look_at_screen": ["Let me see.", "Looking now."], "read_page": ["Reading it now.", "One moment, I am reading."],
           "get_weather": ["Checking the forecast.", "One moment."], "search_in_browser": ["Searching now."], "look_up": ["Looking it up now.", "Let me check."],
           "read_calendar": ["Consulting your calendar."], "run_protocol": ["Right away, {address}."],
           None: ["One moment, {address}.", "Working on it.", "Just a moment.", "Let me think."]}
PATIENCE = 1.6  # seconds of silence before he says so

SLEEP = re.compile(r"(?:stop|cancel|never ?mind|forget it|go to sleep|that(?:'s| is| will be|'ll be) all|"
                   r"(?:no,? )?thank(?: you|s))(?:,? jarvis)?", re.I)
QUIT = re.compile(r"(?:(?:(?:okay|ok|good|and)?[ ,.]*bye[ ,.!]*)+|shut ?down|power off)(?:,? jarvis)?", re.I)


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


def with_company(brain, text, address, said, patience=PATIENCE):
    """The brain's answer, with a short remark first if it is slow to come. Remarks are added to `said`."""
    pieces, spoken = queue.Queue(), threading.Event()
    brain.on_tool = lambda name: pieces.put((name, None)) if name in WORKING else None

    def work():
        try:
            for p in safe_reply(brain, text):
                pieces.put((None, p))
        except Exception as e:
            print(f"  [something went wrong: {type(e).__name__}: {e}]")
            pieces.put((None, "Something went wrong there. The terminal has the details."))
        finally:
            pieces.put(None)

    def remark(kind):
        line = random.choice(WORKING[kind]).replace("{address}", address)
        said.add(line)
        spoken.set()
        return line + " "
    threading.Thread(target=work, daemon=True).start()
    wait = patience
    while True:
        try:
            item = pieces.get(timeout=None if spoken.is_set() else wait)
        except queue.Empty:
            yield remark(None)
            continue
        if item is None:
            return
        tool, piece = item
        if tool:
            if not spoken.is_set():
                yield remark(tool)
        elif piece:
            spoken.set()
            yield piece


class App:
    def __init__(self, cfg, mic, wake, listener, stt, voice, brain, banter, chime=chime, reminders=None, watch=None, tasks=None):
        self.ears = cfg["ears"]
        self.address, self.city = cfg["you"]["address"], cfg["you"].get("city", "")
        self.mic, self.wake, self.listener, self.stt = mic, wake, listener, stt
        self.voice, self.brain, self.chime = voice, brain, chime
        self.banter, self.reminders, self.watch = banter, reminders, watch
        self.tasks = tasks  # background research
        self.warned = False  # told that quitting would lose unfinished work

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
        t0, first, remarks = time.time(), [], set()

        def timed():
            for p in with_company(self.brain, text, self.address, remarks):
                if not first and p.strip() not in remarks:
                    first.append(time.time() - t0)
                yield p

        speech, interrupted = self.say(timed())
        if interrupted and hasattr(self.brain, "halt"):
            self.brain.halt.set()
        self.brain.remember(text, " ".join(s for s in speech.spoken if s not in remarks))
        if first:
            print(f"  [{getattr(self.brain, 'last', 'model')} began answering after {first[0]:.1f}s]")
        return interrupted

    def routine(self, name):
        """Run a named protocol straight away, with no AI model involved."""
        tools = self.brain.tools
        tools.read = False
        out = tools.call("run_protocol", f'{{"name": "{name}"}}')
        print(f"  [protocol {name}: {out}]")
        if tools.pending:
            return tools.question()
        out = out.removeprefix("error: ")
        return out[0].upper() + out[1:].rstrip(".") + "."

    def woken(self):
        self.chime()
        bus.emit("state", value="listening")

    def due(self):
        return bool(self.reminders and self.reminders.ready()) or bool(self.watch and self.watch.ready()) or \
            bool(self.tasks and self.tasks.ready() and not (self.watch and self.watch.meeting))

    def announce(self):
        """Speak what is due: reminders, or something he noticed. Then take a reply, such as 'again in ten minutes'.
        Returns False to quit."""
        noticed = self.watch.take() if self.watch else []
        items = self.reminders.take() if self.reminders else []
        finished = self.tasks.take() if self.tasks and not (self.watch and self.watch.meeting) else []
        reports = [research.announce(r, self.address) for r in finished]
        said = " ".join([text for text, _ in noticed] + reports + ([announcement(items, self.address)] if items else []))
        if not said:
            return True
        for _, alert in noticed:
            show_alert(alert)
        for r in finished:
            if r["points"]:
                bus.emit("focus", type="list", seconds=20, title=(r["topic"][0].upper() + r["topic"][1:])[:70], rows=r["points"])
        if items:
            bus.emit("focus", type="alert", seconds=9, title=items[0][1][:60], note="Reminder", calm=True)
        self.chime()
        notify(said)
        self.say([said])
        # Calendar events stay out of the chat, because the chat goes to an AI model.
        shareable = [t for t, alert in noticed if not (alert or {}).get("calm")]
        self.brain.note_reminder(" ".join(shareable + reports + ([announcement(items, self.address)] if items else [])) or "An event is about to begin.")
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
            if cmd == "quit" and self.tasks and self.tasks.running() and not self.warned:
                self.warned = True
                self.say([f"I am still researching {self.tasks.running()[0][0]}, {self.address}. Say goodbye again to leave it unfinished."])
                wait_quiet(self.mic)
                text = self.hear(8)
                continue
            if cmd == "quit":
                self.say([self.banter.special("goodbye")])
                return False
            if cmd == "sleep":
                if self.waiting():
                    self.brain.tools.cancel()
                self.say([self.banter.special(closing_line(text))])
                return True
            line = None if self.waiting() else self.banter.reply(text)
            routine = None if line or self.waiting() or not getattr(self.brain.tools, "protocols", None) else \
                self.brain.tools.protocols.called(text)
            if self.brain.tools and not self.waiting() and briefing.wanted(text):
                opening = line or f"Your briefing, {self.address}."
                interrupted = self.say(briefing.compose(self.brain.tools, opening, self.city))[1]
            elif routine:
                interrupted = self.say([self.routine(routine[0])])[1]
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
        if hasattr(self.voice, "rehearse"):
            remarks = [s.replace("{address}", self.address) for lines in WORKING.values() for s in lines]
            self.voice.rehearse(remarks + self.banter.lines())
        wait_quiet(self.mic)
        while True:
            print("\n(listening: say \"Jarvis\" and anything you like)")
            call = self.wait_for_call()
            if not (self.announce() if call is None else self.conversation(call)):
                return
            wait_quiet(self.mic)
