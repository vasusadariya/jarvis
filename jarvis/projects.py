"""The user's code projects: finding them, where each was left off, and notes about them.
Projects are only ever read. File names and code are never passed on, just counts, branch names and commit messages."""
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from .mac import ToolError, run

SKIP = {"Library", "node_modules", "venv", "Applications", "Pictures", "Music", "Movies", "dist", "build", "target", "vendor", "Pods"}


def key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def discover(home, depth=4, seconds=8):
    """Folders under home that hold a git repository. Hidden and heavy folders are skipped."""
    found, stop, todo = [], time.time() + seconds, [(Path(home), 0)]
    while todo and time.time() < stop:
        folder, level = todo.pop(0)
        try:
            with os.scandir(folder) as entries:
                inside = [e for e in entries if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        if level and any(e.name == ".git" for e in inside):
            found.append(folder)
        elif level < depth:
            todo += [(Path(e.path), level + 1) for e in inside if e.name[0] != "." and e.name not in SKIP]
    return found


def web_address(folder):
    """The project's page on GitHub or a similar site, from its settings. Login details in it are dropped."""
    try:
        text = (folder / ".git" / "config").read_text(errors="replace")
    except OSError:
        return ""
    m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', text)
    m = m and re.match(r"(?:https?://(?:[^@/]+@)?|(?:ssh://)?git@)([\w.-]+)[:/](.+?)(?:\.git)?/?$", m[1])
    return f"https://{m[1]}/{m[2]}" if m else ""


def names(folder):
    """What the user might call it: the folder, the repository and the title of its README."""
    out = [folder.name, web_address(folder).rsplit("/", 1)[-1]]
    for readme in ("README.md", "readme.md", "Readme.md"):
        try:
            with open(folder / readme, errors="replace") as f:
                title = re.search(r"^#\s+(.+)$", f.read(2000), re.M)
        except OSError:
            continue
        if title:
            out.append(re.split(r"\s[-|:\u2013\u2014]\s|:\s", re.sub(r"[*_`]|<[^>]+>|!?\[[^\]]*\]\([^)]*\)", "", title[1]))[0].strip())
        break
    return [n for n in out if key(n)]


def git(folder, *args):
    # No locks and no helper programs: looking must not change anything or run anything.
    return run("git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(folder), *args, timeout=8)


def ago(then, now=None):
    days = ((now or datetime.now()).date() - then.date()).days
    if days <= 0:
        return f"today at {then.hour % 12 or 12}:{then.minute:02d} {'AM' if then.hour < 12 else 'PM'}"
    return "yesterday" if days == 1 else f"{days} days ago" if days < 60 else f"in {then:%B %Y}"


class Projects:
    def __init__(self, path, home=None):
        self.path, self.home = path, home or Path.home()
        self._found, self._looked = [], 0.0
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._db()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS project_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, text TEXT, saved TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS last_project (one INTEGER PRIMARY KEY CHECK (one = 1), project TEXT)")
        path.chmod(0o600)

    def _db(self):
        return sqlite3.connect(self.path, timeout=5)

    # --- finding them ---

    def scan(self):
        with self._lock:
            self._found = [(f, names(f)) for f in discover(self.home)]
            self._looked = time.time()

    def scan_soon(self):
        threading.Thread(target=self.scan, daemon=True).start()

    def folders(self):
        if not self._looked:
            self.scan()
        return [f for f, _ in self._found if f.is_dir()]

    def _match(self, said):
        want = key(re.sub(r"\b(?:my|the|project|repo|repository|folder|app)\b", " ", said.lower())) or key(said)
        best, top = None, 0.0
        for folder, called in self._found:
            for n in map(key, called):
                shorter, longer = sorted((want, n), key=len)
                score = 2.0 if want == n else len(shorter) / len(longer) if len(shorter) >= 4 and shorter in longer else 0
                if score > top:
                    best, top = folder, score
        return best

    def find(self, said):
        """The project meant, or the current one when no name is given."""
        if not said.strip():
            return self.current()
        self.folders()
        found = self._match(said)
        if not found and time.time() - self._looked > 20:  # it may be new
            self.scan()
            found = self._match(said)
        if not found:
            raise ToolError(f"no project matches '{said}'. Projects found: {', '.join(f.name for f in self.folders()[:15]) or 'none'}")
        return found

    def current(self):
        """The one opened last through Jarvis, otherwise the one worked on most recently."""
        with closing(self._db()) as db:
            row = db.execute("SELECT project FROM last_project").fetchone()
        if row and Path(row[0]).is_dir():
            return Path(row[0])
        recent = self.recent(1)
        if not recent:
            raise ToolError("no projects were found on this Mac")
        return recent[0][0]

    def set_current(self, folder):
        with closing(self._db()) as db, db:
            db.execute("INSERT OR REPLACE INTO last_project VALUES (1, ?)", (str(folder),))

    def recent(self, limit=10):
        """[(folder, time last worked on)], newest first. Uses file times, so it is quick."""
        def touched(f):
            times = [0.0]
            for part in ("index", "HEAD", "logs/HEAD"):
                try:
                    times.append((f / ".git" / part).stat().st_mtime)
                except OSError:
                    pass
            return max(times)
        return sorted(((f, datetime.fromtimestamp(touched(f))) for f in self.folders()), key=lambda x: x[1], reverse=True)[:limit]

    # --- where it was left ---

    def status(self, folder):
        """Facts about a project. Values are None where git could not say."""
        out = {"name": folder.name, "branch": None, "commit": None, "when": None, "unsaved": None, "unpushed": None, "todos": None}

        def ask(*args):
            try:
                return git(folder, *args)
            except ToolError:
                return None
        out["branch"] = ask("branch", "--show-current") or None
        last = ask("log", "-1", "--format=%ct%x09%s")
        if last:
            seconds, _, message = last.partition("\t")
            out["when"], out["commit"] = datetime.fromtimestamp(int(seconds)), message[:120]
        changed = ask("status", "--porcelain")
        out["unsaved"] = None if changed is None else len(changed.splitlines())
        ahead = ask("rev-list", "--count", "@{upstream}..HEAD")
        out["unpushed"] = int(ahead) if ahead and ahead.isdigit() else None
        todos = ask("grep", "-IcE", r"(TODO|FIXME)\b")
        out["todos"] = sum(int(line.rsplit(":", 1)[1]) for line in todos.splitlines()) if todos else 0
        out["notes"] = self.notes(folder)
        return out

    # --- notes ---

    def notes(self, folder=None):
        """[(number, text, day saved, project folder)]"""
        with closing(self._db()) as db:
            rows = db.execute("SELECT id, text, saved, project FROM project_notes ORDER BY id").fetchall()
        return [r for r in rows if folder is None or r[3] == str(folder)]

    def add_note(self, folder, text):
        with closing(self._db()) as db, db:
            db.execute("INSERT INTO project_notes (project, text, saved) VALUES (?, ?, ?)", (str(folder), text, date.today().isoformat()))

    def finish(self, number):
        """Remove a note. Returns its text, or None."""
        found = next((n for n in self.notes() if n[0] == number), None)
        if found:
            with closing(self._db()) as db, db:
                db.execute("PRAGMA secure_delete = ON")
                db.execute("DELETE FROM project_notes WHERE id = ?", (number,))
        return found and found[1]

    def clear(self):
        with closing(self._db()) as db, db:
            db.execute("DELETE FROM project_notes")
            db.execute("DELETE FROM last_project")


def describe(s, now=None):
    """The facts as text for the model, which words the answer."""
    parts = [f"Project {s['name']}."]
    if s["branch"]:
        parts.append(f"Branch {s['branch']}.")
    parts.append(f"Last commit {ago(s['when'], now)}: '{s['commit']}'." if s["commit"] else "No commits yet.")
    if s["unsaved"] is not None:
        parts.append(f"{s['unsaved']} files changed but not committed." if s["unsaved"] else "Everything is committed.")
    if s["unpushed"]:
        parts.append(f"{s['unpushed']} commits not pushed.")
    if s["todos"]:
        parts.append(f"{s['todos']} TODO or FIXME comments in the code.")
    parts.append("Open notes: " + " ".join(f"#{n} (saved {day}): {text}." for n, text, day, _ in s["notes"]) if s["notes"] else "No open notes.")
    return " ".join(parts)


def show(notes):
    return "\n".join(f"#{n} [{Path(project).name}] (saved {day}): {text}" for n, text, day, project in notes)
