"""Named routines: a list of tools run in order. They use the same tools, so the same safety rules apply."""
import json
import re
import tomllib

# Only these may be part of a routine.
STEPS = {"open_app", "close_app", "close_all_apps", "open_website", "search_in_browser", "set_volume", "stay_quiet", "display",
         "set_reminder", "browser", "open_project"}


def key(name):
    """'Initiate the Work Mode protocol' -> 'work'"""
    name = re.sub(r"^\W*(?:please\s+)?(?:activate|initiate|start|run|begin|engage|enable|launch|switch to|go to|enter)\s+", "", name.lower())
    name = re.sub(r"\b(?:the|protocol|mode|routine|please|now)\b", " ", name)
    return re.sub(r"[^a-z0-9]", "", name)


class Protocols:
    def __init__(self, defaults, own):
        self._defaults, self._own = defaults, own

    def all(self):
        found = {}
        if self._defaults.exists():
            with open(self._defaults, "rb") as f:
                found.update(tomllib.load(f))
        if self._own.exists():
            found.update(json.loads(self._own.read_text()))
        return found

    def find(self, name):
        k = key(name)
        return next(((n, p) for n, p in self.all().items() if k and key(n) == k), None)

    def called(self, text):
        """The routine when the whole sentence is a request for one, else None. A bare name needs 'mode' or 'protocol'."""
        t = " ".join(text.lower().split()).rstrip(".!?")
        found = self.find(t)
        if found and (t == found[0].lower() or re.search(r"\b(?:mode|protocol|routine)\b", t)
                      or re.match(r"(?:please )?(?:activate|initiate|start|run|begin|engage|launch|enter)\b", t)):
            return found
        return None

    def save(self, name, steps):
        own = json.loads(self._own.read_text()) if self._own.exists() else {}
        own = {n: p for n, p in own.items() if key(n) != key(name)}
        own[name.lower()] = {"steps": steps}
        self._own.parent.mkdir(parents=True, exist_ok=True)
        self._own.write_text(json.dumps(own, indent=1))

    def delete(self, name):
        own = json.loads(self._own.read_text()) if self._own.exists() else {}
        left = {n: p for n, p in own.items() if key(n) != key(name)}
        self._own.write_text(json.dumps(left, indent=1)) if self._own.exists() else None
        return len(left) < len(own)
