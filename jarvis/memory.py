"""Things the user asked Jarvis to remember. One SQLite file on this Mac, never committed."""
import os
import re
import sqlite3
from contextlib import closing
from datetime import date

STOP = set("""a about am an and any are as at be been by can could did do does for from had has have he her him his how i if in
is it its jarvis just know let me my no not of on or our please remember forget she should so tell that the their them then there
these they this to us was we were what when where which who whose why will with would you your yours sir""".split())
SECRET = re.compile(r"\b(?:passwords?|passcodes?|passphrase|otp|cvv|cvc|api keys?|private key|secret key|seed phrase|"
                    r"(?:atm|card|upi|debit|credit|bank|phone|sim) pin|pin number)\b|"
                    r"(?:\d[ -]?){12,19}|\b(?:sk|gsk|ghp|AIza)[-_A-Za-z0-9]{12,}", re.I)


def words(text):
    """Meaningful words with common endings removed, so 'reviews' finds 'review'."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        for end in ("ings", "ing", "ies", "ed", "es", "s"):
            if w.endswith(end) and len(w) - len(end) >= 3:
                w = w[:-len(end)] + ("y" if end == "ies" else "")
                break
        out.add(w.rstrip("e") if len(w) > 4 else w)
    return out


class Memory:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._db()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, saved TEXT)")
        os.chmod(path, 0o600)

    def _db(self):  # one connection per call, because tools run on another thread
        return sqlite3.connect(self.path, timeout=5)

    def all(self):
        with closing(self._db()) as db:
            return db.execute("SELECT id, text, saved FROM facts ORDER BY id").fetchall()

    def get(self, fact_id):
        return next((f for f in self.all() if f[0] == fact_id), None)

    def add(self, text, replaces=None):
        """Returns False if exactly this is already saved."""
        text = " ".join(text.split())
        if any(f[1].lower() == text.lower() for f in self.all()):
            return False
        with closing(self._db()) as db, db:
            if replaces is not None:
                db.execute("DELETE FROM facts WHERE id = ?", (replaces,))
            db.execute("INSERT INTO facts (text, saved) VALUES (?, ?)", (text, date.today().isoformat()))
        return True

    def delete(self, fact_id):
        with closing(self._db()) as db, db:
            db.execute("PRAGMA secure_delete = ON")
            return db.execute("DELETE FROM facts WHERE id = ?", (fact_id,)).rowcount > 0

    def clear(self):
        with closing(self._db()) as db:
            db.execute("DELETE FROM facts")
            db.commit()
            db.execute("VACUUM")

    def search(self, query, limit=5):
        """Best matches first. Rare words count for more."""
        facts = [(f, words(f[1])) for f in self.all()]
        want = words(query)
        scored = []
        for f, have in facts:
            score = sum(1 / sum(w in other for _, other in facts) for w in want & have)
            if score:
                scored.append((score, f[0], f))
        return [f for _, _, f in sorted(scored, reverse=True)[:limit]]


def show(facts):
    return "\n".join(f"#{i} (saved {day}): {text}" for i, text, day in facts)
