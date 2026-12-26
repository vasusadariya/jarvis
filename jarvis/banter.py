"""Instant replies from banter.toml."""
import difflib
import random
import re
import tomllib
from datetime import datetime

from .config import ROOT
from .ears import NAME


def key(text):
    """'Hey, are you there, Jarvis?' -> 'areyouthere'"""
    text = re.sub(rf"\b{NAME}\b", " ", text.lower().replace("\u2019", "'"))
    text = re.sub(r"^\W*(?:hey|okay|ok|oh|so)\b(?=\W+\w)(?!\W+there\W*$)", " ", text)
    return re.sub(r"[^a-z0-9]", "", text)


class Banter:
    def __init__(self, address, path=ROOT / "banter.toml"):
        with open(path, "rb") as f:
            self._data = tomllib.load(f)
        self.address = address
        self._lines = {key(h): tuple(entry["say"]) for entry in self._data.get("line", []) for h in entry["hear"]}
        self._last = {}

    def _pick(self, options):
        fresh = [o for o in options if o != self._last.get(options)] or list(options)
        self._last[options] = choice = random.choice(fresh)
        hour = datetime.now().hour
        part = "morning" if 4 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening"
        return choice.replace("{address}", self.address).replace("{daypart}", part)

    def special(self, name):
        return self._pick(tuple(self._data[name]["say"]))

    def reply(self, text):
        """A line if the whole sentence is one Jarvis knows, else None."""
        k = key(text)
        if k not in self._lines:
            # Allow one misheard letter in longer phrases.
            near = difflib.get_close_matches(k, self._lines, n=1, cutoff=0.92) if len(k) >= 8 else []
            if not near:
                return None
            k = near[0]
        return self._pick(self._lines[k])
