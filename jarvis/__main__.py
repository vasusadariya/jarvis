"""python -m jarvis            talk to Jarvis
python -m jarvis --text     type instead of talking
python -m jarvis --no-hud   talk to Jarvis without the display
python -m jarvis --check    test keys, models, mic and voice
python -m jarvis --memory   show all saved notes and reminders
python -m jarvis --forget-all   delete all of it"""
import argparse
import os
import sys

from . import config
from .hud import bus


def open_display(cfg, brain):
    """Start the display and give a window left open from last time a moment to reconnect."""
    import threading
    import time

    from .hud import telemetry
    if not bus.start(config.MEMORY.with_name("hud_token")):
        print("  [the display is off: is another Jarvis running?]")
        return
    threading.Thread(target=telemetry, args=(brain.tools, cfg["you"].get("city", "")), daemon=True).start()
    for _ in range(12):
        if bus.watched:
            return
        time.sleep(0.25)
    bus.show()
    for _ in range(16):  # so that the greeting is seen as well as heard
        if bus.watched:
            time.sleep(1)
            return
        time.sleep(0.25)


def build_brain(cfg):
    from .brain import Brain
    from .agenda import Calendar
    from .memory import Memory
    from .projects import Projects
    from .protocols import Protocols
    from .reminders import Reminders
    from .research import Research, Web, Writer
    from .tools import Toolbox
    from .watch import Watch
    models = config.usable_models(cfg)
    web = Web(os.environ.get("GROQ_API_KEY", ""), os.environ.get("TAVILY_API_KEY", ""))
    research = Research(web, Writer(models), config.REPORTS, cfg["you"].get("city", ""), cfg["you"]["address"])
    calendar = Calendar(os.environ.get("GOOGLE_CALENDAR_ICS", ""))
    return Brain(models, cfg["you"]["address"], cfg["brain"]["max_turns"],
                 tools=Toolbox(cfg["you"].get("city", ""), Memory(config.MEMORY), cfg["you"]["address"],
                               Reminders(config.MEMORY), calendar,
                               Protocols(config.ROOT / "protocols.toml", config.MEMORY.with_name("protocols.json")),
                               Watch(cfg["you"]["address"], calendar), Projects(config.MEMORY), research))


def memory_command(erase):
    from . import projects, reminders, research
    from .memory import Memory, show
    m, r, p = Memory(config.MEMORY), reminders.Reminders(config.MEMORY), projects.Projects(config.MEMORY)
    print("Notes:\n" + (show(m.all()) or "none"))
    print("Reminders:\n" + (reminders.show(r.all()) or "none"))
    print("Project notes:\n" + (projects.show(p.notes()) or "none"))
    library = research.Research(None, None, config.REPORTS)
    print("Research reports:\n" + ("\n".join(f"{when[:10]}: {topic}" for topic, when, _ in library.reports()) or "none"))
    if erase and (library.reports() or m.all() or r.all() or p.notes()):
        if input("Delete all of this for good? Type yes: ").strip().lower() == "yes":
            r.clear()
            p.clear()
            library.clear()
            m.clear()
            print("Deleted.")
        else:
            print("Nothing was deleted.")


def text_mode(cfg):
    from . import briefing
    from .app import announcement, closing_line, command, safe_reply
    from .banter import Banter
    from .ears import addressed
    brain, banter = build_brain(cfg), Banter(cfg["you"]["address"])
    print("Type to Jarvis. Say 'goodbye' to leave.")
    while True:
        if brain.tools.reminders.ready():
            print("Jarvis:", announcement(brain.tools.reminders.take(), cfg["you"]["address"]))
        try:
            q = input("You:    ").strip()
        except EOFError:
            return
        if not q:
            continue
        q = addressed(q)[1] or q
        cmd = command(q)
        if cmd == "quit":
            print("Jarvis:", banter.special("goodbye"))
            return
        line = None if brain.tools.pending else banter.reply(q)
        if cmd == "sleep":
            brain.tools.cancel()
            line = banter.special(closing_line(q))
        if cmd is None and not brain.tools.pending and briefing.wanted(q):
            opening = line or f"Your briefing, {cfg['you']['address']}."
            line = "".join(briefing.compose(brain.tools, opening, cfg["you"].get("city", "")))
        if line:
            print("Jarvis:", line)
            continue
        print("Jarvis: ", end="", flush=True)
        parts = []
        for p in safe_reply(brain, q):
            parts.append(p)
            print(p, end="", flush=True)
        print()
        brain.remember(q, "".join(parts))


def check(cfg):
    ok = True

    def step(name, fn):
        nonlocal ok
        try:
            print(f"OK    {name}: {fn()}")
        except Exception as e:
            ok = False
            print(f"FAIL  {name}: {e}")

    def brain_ok(m):
        from .brain import Brain, BrainError
        notes = []
        try:
            return "".join(Brain([m], log=notes.append).reply("Say: online.")).strip()
        except BrainError as e:
            raise RuntimeError(f"{e} {' '.join(notes)}") from None

    def mic():
        import numpy as np
        from .ears import FRAME, RATE, Mic
        print("      say something for 3 seconds...")
        m = Mic(cfg["ears"].get("microphone"))
        try:
            loud = max(int(np.abs(m.read().astype(int)).max()) for _ in range(3 * RATE // FRAME))
        finally:
            m.close()
        if loud < 300:
            raise RuntimeError(f"almost silent (peak {loud}). Allow the microphone for your terminal in "
                               "System Settings > Privacy & Security > Microphone, then restart the terminal")
        return f"peak level {loud}"

    def speech_models():
        from .ears import Listener, Transcriber, WakeWord
        WakeWord(0.5), Listener(0.8), Transcriber(cfg["ears"]["whisper"])
        return "loaded"

    def voice():
        from .voice import Speech, make_voice
        s = Speech(make_voice(cfg["voice"]), ["Audio check complete."])
        s.wait()
        if s.error:
            raise s.error
        return "you should have heard 'Audio check complete'"

    def weather():
        from .tools import get_weather
        return get_weather(cfg["you"].get("city"))

    def web_search():
        from .research import Limited, Web
        try:
            text, urls = Web(os.environ.get("GROQ_API_KEY", ""), os.environ.get("TAVILY_API_KEY", "")).search("What is today's top news in India?", brief=True)
        except Limited:
            raise RuntimeError("the free limit is used up for now, try again in a minute") from None
        return f"{' '.join(text.split())[:90]}... ({len(urls)} sources)"

    def calendar():
        from datetime import date

        from .agenda import Calendar
        found = Calendar(os.environ["GOOGLE_CALENDAR_ICS"]).events(date.today(), 7)
        return f"connected, {len(found)} events in the next 7 days"

    models = config.usable_models(cfg)
    if not models:
        ok = False
        print("FAIL  brain: no API key found in .env")
    for m in models:
        step(f"brain, {m['name']}", lambda m=m: brain_ok(m))
    step("weather", weather)
    if os.environ.get("GROQ_API_KEY", "").strip() or os.environ.get("TAVILY_API_KEY", "").strip():
        step("web search", web_search)
    else:
        print("SKIP  web search: no GROQ_API_KEY or TAVILY_API_KEY in .env")
    if os.environ.get("GOOGLE_CALENDAR_ICS", "").strip():
        step("calendar", calendar)
    else:
        print("SKIP  calendar: no GOOGLE_CALENDAR_ICS in .env")
    step("speech models", speech_models)
    step("microphone", mic)
    step("voice", voice)
    return 0 if ok else 1


def main():
    p = argparse.ArgumentParser(prog="jarvis", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--text", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--memory", action="store_true")
    g.add_argument("--forget-all", action="store_true")
    g.add_argument("--no-hud", action="store_true")
    a = p.parse_args()
    cfg = config.load()
    try:
        if a.check:
            return check(cfg)
        if a.memory or a.forget_all:
            return memory_command(a.forget_all)
        if a.text:
            return text_mode(cfg)
        if not config.usable_models(cfg):
            return "No API key found. Copy .env.example to .env and add GEMINI_API_KEY."
        if not (config.MODELS / "hey_jarvis_v0.1.onnx").exists():
            return "Speech models are missing. Run: python -m jarvis.download"
        print("Waking up...")
        from concurrent.futures import ThreadPoolExecutor

        import numpy as np

        from .app import App
        from .banter import Banter
        from .ears import Listener, Mic, Transcriber, WakeWord
        from .voice import make_voice
        e, mic, voice = cfg["ears"], None, None
        try:
            brain = build_brain(cfg)
            brain.warm()
            # Everything slow happens side by side: the display opens while the speech models load.
            with ThreadPoolExecutor() as side:
                shown = side.submit(open_display, cfg, brain) if not a.no_hud and cfg.get("hud", {}).get("enabled", True) else None
                parts = [side.submit(f) for f in (lambda: WakeWord(e["wake_threshold"]), lambda: Listener(e["end_silence"]),
                                                  lambda: Transcriber(e["whisper"]), lambda: make_voice(cfg["voice"]))]
                wake, listener, stt, voice = (p.result() for p in parts)
                side.submit(voice.prepare, "Good day, sir.")  # the first use of a model is its slowest
                side.submit(stt.raw, np.zeros(16000, dtype=np.float32))
                if shown:
                    shown.result()
            mic = Mic(e.get("microphone"))
            brain.tools.projects.scan_soon()
            watch = brain.tools.watch if cfg.get("watch", {}).get("enabled", True) else None
            if watch:
                watch.start()
            App(cfg, mic, wake, listener, stt, voice, brain, Banter(cfg["you"]["address"]),
                reminders=brain.tools.reminders, watch=watch, tasks=brain.tools.research).run()
        finally:
            bus.stop()
            if voice and hasattr(voice, "close"):
                voice.close()
            if mic:
                mic.close()
    except KeyboardInterrupt:
        print("\nGoodbye.")


if __name__ == "__main__":
    sys.exit(main())
