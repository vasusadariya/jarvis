"""Speaking up without being asked. Everything is measured on this Mac and nothing is sent anywhere."""
import ctypes
import sys
import threading
import time
from datetime import datetime, timedelta

from .hud import bus
from .reminders import clock

HOUR = 3600


def idle_seconds():
    """How long since the user last touched the keyboard or mouse."""
    if sys.platform != "darwin":
        return 0.0
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        f = cg.CGEventSourceSecondsSinceLastEventType
        f.restype, f.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]
        return f(0, 0xFFFFFFFF)
    except (OSError, AttributeError):
        return 0.0


def duration(seconds):
    h, m = divmod(round(seconds / 60), 60)
    parts = [f"{n} {word}{'' if n == 1 else 's'}" for n, word in ((h, "hour"), (m, "minute")) if n]
    return " and ".join(parts) or "a moment"


def readings():
    """What the watcher needs to know about the Mac right now."""
    import psutil
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    memory, hungry = psutil.virtual_memory().percent, None
    if memory >= 92:
        use = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            if p.info["memory_info"]:
                name = (p.info["name"] or "").split(" Helper")[0]
                use[name] = use.get(name, 0) + p.info["memory_info"].rss
        if use:
            name = max(use, key=use.get)
            hungry = (name, use[name] / 2**30)
    names = {(p.info["name"] or "") for p in psutil.process_iter(["name"])}
    return {"battery": battery and battery.percent, "charging": bool(battery and battery.power_plugged), "memory": memory,
            "hungry": hungry, "idle": idle_seconds(), "meeting": "CptHost" in names}  # Zoom's meeting process


class Watch:
    """Decides what is worth saying. Each kind of remark has its own limit, so he never nags."""

    def __init__(self, address, calendar=None, now=datetime.now):
        self.address, self.calendar, self._now = address, calendar, now
        self.quiet_until = None
        self._said = {}       # kind of remark -> when it was last made
        self._events = set()
        self._since = now()   # start of the present stretch of work
        self._full = 0        # checks in a row with memory full
        self._queue = []
        self.meeting = False  # in a Zoom call

    # --- used by the voice loop ---

    def ready(self):
        return bool(self._queue)

    def take(self):
        out, self._queue = self._queue, []
        return out

    def hush(self, minutes):
        self.quiet_until = self._now() + timedelta(minutes=minutes)
        self._queue = []

    # --- deciding ---

    def _once(self, kind, every):
        last, now = self._said.get(kind), self._now()
        if last and (now - last).total_seconds() < every:
            return False
        self._said[kind] = now
        return True

    def check(self, r):
        """Remarks due for these readings, as (text to say, alert for the display or None)."""
        now, out = self._now(), []
        if r["idle"] > 600:
            self._since = now  # ten minutes away counts as a break
        away = r["idle"] > 300
        if r["charging"]:
            self._said.pop("battery", None)
            self._said.pop("battery low", None)
        elif r["battery"] is not None:
            level = round(r["battery"])
            if level <= 10 and self._once("battery", 24 * HOUR):
                self._said["battery low"] = now
                out.append((f"Battery at {level} percent, {self.address}. Charger, now.", {"title": f"Battery {level}%", "note": "Connect power"}))
            elif level <= 20 and self._once("battery low", 24 * HOUR):
                out.append((f"{self.address.capitalize()}, the battery is at {level} percent. I would suggest a charger.",
                            {"title": f"Battery {level}%", "note": "Connect power soon"}))
        if self.quiet_until and now < self.quiet_until:
            return [o for o in out if self._said.get("battery") == now]  # only the last warning breaks a requested silence
        if self.calendar and self.calendar.connected:
            try:
                for start, title, all_day in self.calendar.events(now.date()):
                    left = (start - now).total_seconds() / 60
                    if not all_day and 0 < left <= 10 and (start, title) not in self._events:
                        self._events.add((start, title))
                        out.append((f"{self.address.capitalize()}, {title.rstrip('.!?')} begins in {duration(left * 60)}.",
                                    {"title": title[:60], "note": f"At {clock(start)}", "calm": True}))
            except Exception:  # a calendar hiccup is reported when he is asked, not out of the blue
                pass
        if away:
            return out
        self._full = self._full + 1 if r["hungry"] else 0
        if self._full >= 4 and self._once("memory", 3 * HOUR):
            name, size = r["hungry"]
            out.append((f"Memory is {round(r['memory'])} percent full, {self.address}. {name} alone is using {size:.1f} gigabytes. "
                        "Closing it would help.", {"title": f"Memory {round(r['memory'])}%", "note": f"{name}, {size:.1f} GB"}))
        worked = (now - self._since).total_seconds()
        if 1 <= now.hour < 5 and worked > 1800 and self._once("late", 8 * HOUR):
            self._said["break"] = now  # one remark about working too long is enough
            out.append((f"It is {clock(now)}, {self.address}, and you have been at this for {duration(worked)}. "
                        "I mention it purely for the record.", None))
        elif worked >= 3 * HOUR and self._once("break", 3 * HOUR):
            out.append((f"You have been working for {duration(worked)} without a break, {self.address}. "
                        "I am told humans benefit from them.", None))
        return out

    def run(self):
        """Look around every 15 seconds, for as long as Jarvis runs."""
        while True:
            time.sleep(15)
            try:
                r = readings()
                self.meeting = r["meeting"]
                found = self.check(r)
                if r["meeting"]:  # never talk over a call
                    from .tools import notify
                    for text, _ in found:
                        notify(text)
                else:
                    self._queue += found
            except Exception:  # looking out for the user must never take Jarvis down
                continue

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()


def show_alert(alert):
    if alert:
        bus.emit("focus", type="alert", seconds=9, **alert)
