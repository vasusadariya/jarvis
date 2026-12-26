"""python -m jarvis            talk to Jarvis
python -m jarvis --text     type instead of talking
python -m jarvis --check    test keys, models, mic and voice
python -m jarvis --memory   show everything Jarvis has saved
python -m jarvis --forget-all   delete all of it"""
import argparse
import sys

from . import config


def build_brain(cfg):
    from .brain import Brain
    from .memory import Memory
    from .tools import Toolbox
    return Brain(config.usable_models(cfg), cfg["you"]["address"], cfg["brain"]["max_turns"],
                 tools=Toolbox(cfg["you"].get("city", ""), Memory(config.MEMORY), cfg["you"]["address"]))


def memory_command(erase):
    from .memory import Memory, show
    m = Memory(config.MEMORY)
    print(show(m.all()) or "Nothing is saved.")
    if erase and m.all():
        if input("Delete all of this for good? Type yes: ").strip().lower() == "yes":
            m.clear()
            print("Deleted.")
        else:
            print("Nothing was deleted.")


def text_mode(cfg):
    from .app import closing_line, command, safe_reply
    from .banter import Banter
    from .ears import addressed
    brain, banter = build_brain(cfg), Banter(cfg["you"]["address"])
    print("Type to Jarvis. Say 'goodbye' to leave.")
    while True:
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

    models = config.usable_models(cfg)
    if not models:
        ok = False
        print("FAIL  brain: no API key found in .env")
    for m in models:
        step(f"brain, {m['name']}", lambda m=m: brain_ok(m))
    step("weather", weather)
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
        from .app import App
        from .banter import Banter
        from .ears import Listener, Mic, Transcriber, WakeWord
        from .voice import make_voice
        e = cfg["ears"]
        wake, listener = WakeWord(e["wake_threshold"]), Listener(e["end_silence"])
        stt, voice = Transcriber(e["whisper"]), make_voice(cfg["voice"])
        mic = Mic(e.get("microphone"))
        try:
            App(cfg, mic, wake, listener, stt, voice, build_brain(cfg), Banter(cfg["you"]["address"])).run()
        finally:
            mic.close()
    except KeyboardInterrupt:
        print("\nGoodbye.")


if __name__ == "__main__":
    sys.exit(main())
