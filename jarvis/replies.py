"""What to say when an action has worked, without asking an AI model to word it."""
import random
import re


def cap(s):
    return s[:1].upper() + s[1:]


def site(address):
    name = re.sub(r"^www\.|\.(?:com|org|net|in|io|dev|ai|co|co\.in)$", "", address)
    return {"github": "GitHub", "youtube": "YouTube", "mail.google": "Gmail", "linkedin": "LinkedIn", "chatgpt": "ChatGPT",
            "stackoverflow": "Stack Overflow"}.get(name, cap(name.split(".")[0]))


def spoken_result(name, out, address):
    """One short sentence for a tool's result, or None when a model has to look at it (errors, facts, questions)."""
    if out.startswith(("error", "waiting for the user")):
        return None
    if name == "open_app":
        app = out.removeprefix("opened ")
        return f"Opening {app}."
    if name == "close_app":
        return out if out.endswith(".") else None
    if name == "open_website":
        places = [site(p) for p in re.split(r", | and ", out.removeprefix("opened "))]
        return f"Opening {places[0] if len(places) == 1 else ', '.join(places[:-1]) + ' and ' + places[-1]}."
    if name == "search_in_browser":
        return f"The results are up, {address}."
    if name == "set_volume":
        level = re.search(r"\d+", out)[0]
        return "Muted." if level == "0" else f"Volume at {level} percent."
    if name == "set_reminder":
        m = re.match(r"set: '(.*)' (.+?)(?:, repeating (\w+))?$", out)
        if not m:
            return None
        when = m[2] + (f", {'every day' if m[3] == 'daily' else 'every week' if m[3] == 'weekly' else 'on weekdays'}" if m[3] else "")
        if "timer" in m[1].lower():
            return f"Timer set, {address}. It ends {when.removeprefix('today ')}."
        return f"I shall remind you {when}: {m[1].rstrip('.')}."
    if name == "browser":
        return {"done": "Done.", "the video is paused": "Paused.", "the video is playing": "Playing."}.get(out) or (
            cap(out) + "." if out.startswith(("switched to", "closed")) else None)
    if name == "type_text":
        return f"Searching for {out[14:-1]}." if out.startswith("searched for '") else f"It is written, {address}. Please check it before you send it."
    if name in ("remember", "project_note"):
        return random.choice([f"Noted, {address}.", "I shall remember that."])
    if name == "research":
        return f"I am on it, {address}. I shall speak up when it is done." if out.startswith("started") else f"It is in the queue, {address}."
    if name == "add_event":
        return f"The event is filled in, {address}. Press Save when you are happy with it."
    if name in ("cancel_reminder", "stay_quiet", "display", "click", "save_protocol", "delete_protocol", "finish_project_note"):
        return cap(re.sub(r"\. The user can start it.*", "", out)).rstrip(".") + "."
    if name == "run_protocol":
        return cap(out).rstrip(".") + "."
    if name == "research_task" and out.startswith(("opened", "stopped")):
        return cap(out) + "."
    return None
