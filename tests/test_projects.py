import json
import os
import subprocess
from datetime import datetime

import pytest

from jarvis import projects, tools
from jarvis.projects import Projects, ago, describe, discover, names, web_address
from jarvis.tools import Toolbox


def g(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=T", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


def make(folder, readme=None, remote=None, message="First version"):
    folder.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(folder)], check=True)
    if remote:
        g(folder, "remote", "add", "origin", remote)
    (folder / "app.py").write_text("print(1)  # TODO: secretplan\n")
    if readme:
        (folder / "README.md").write_text(readme)
    g(folder, "add", ".")
    g(folder, "commit", "-q", "-m", message)
    return folder


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    make(h / "Downloads" / "jarvis", "# Jarvis\n")
    make(h / "code" / "radar", "# JobRadar - find work\n", "git@github.com:vasu/radar.git", "Add email finder")
    make(h / "code" / "deep" / "er" / "alibi")
    make(h / "Library" / "hidden")
    make(h / "code" / "web" / "node_modules" / "dep")
    os.utime(h / "code" / "radar" / ".git" / "index", (2e9, 2e9))
    return h


@pytest.fixture
def box(home, tmp_path, monkeypatch):
    opened = []
    real = tools.run
    monkeypatch.setattr(tools, "run", lambda *a, **k: opened.append(a) or "")
    monkeypatch.setattr(projects, "run", real)
    monkeypatch.setattr(tools, "installed_apps", lambda: ["Visual Studio Code"])
    b = Toolbox(projects=Projects(tmp_path / "m.db", home))
    b.opened = opened
    return b


def test_discover_skips_heavy_and_hidden_folders(home):
    assert sorted(f.name for f in discover(home)) == ["alibi", "jarvis", "radar"]


@pytest.mark.parametrize("url,want", [("git@github.com:v/radar.git", "https://github.com/v/radar"), ("https://github.com/v/radar", "https://github.com/v/radar"),
                                      ("https://v:ghp_secret@github.com/v/radar.git", "https://github.com/v/radar"), ("/srv/radar", "")])
def test_web_address_drops_login_details(tmp_path, url, want):
    assert web_address(make(tmp_path / "p", remote=url)) == want


@pytest.mark.parametrize("said,want", [("my JobRadar project", "radar"), ("job radar", "radar"), ("radar", "radar"), ("Jarvis", "jarvis"),
                                       ("alibi repo", "alibi"), ("", "radar")])
def test_finding_by_any_of_its_names(box, said, want):
    assert box.projects.find(said).name == want


def test_unknown_name_lists_what_exists(box):
    out = box.call("project_status", '{"name": "basera"}')
    assert out.startswith("error: no project matches 'basera'") and "radar" in out


def test_open_and_where_did_i_leave_off(box, home):
    radar = home / "code" / "radar"
    (radar / "app.py").write_text("changed")
    (radar / "private_name.txt").write_text("x")
    before = {p: p.stat().st_mtime_ns for p in (radar / ".git").rglob("*") if p.is_file()}
    out = box.call("open_project", '{"name": "job radar"}')
    assert box.opened == [("open", "-a", "Visual Studio Code", str(radar)), ("open", "https://github.com/vasu/radar")]
    assert "'Add email finder'" in out and "2 files changed" in out and "today at" in out
    assert "private_name" not in out and "secretplan" not in out and str(home) not in out  # counts only
    assert {p: p.stat().st_mtime_ns for p in (radar / ".git").rglob("*") if p.is_file()} == before  # nothing was touched
    assert box.call("project_status", "{}").startswith("Project radar.")  # now the current one


def test_notes_belong_to_a_project_and_survive(box, home):
    box.call("open_project", '{"name": "radar"}')
    assert box.call("project_note", '{"note": "The login page needs testing."}') == "noted for radar: The login page needs testing."
    box.call("project_note", json.dumps({"note": "Record a demo", "name": "jarvis"}))
    again = Projects(box.projects.path, home)
    assert again.current().name == "radar" and [n[1] for n in again.notes(again.current())] == ["The login page needs testing"]
    assert "login page" in box.call("project_status", "{}") and "demo" not in box.call("project_status", "{}")
    assert box.call("finish_project_note", '{"number": 1}') == "removed the note: The login page needs testing"
    assert "No open notes" in box.call("project_status", '{"name": "radar"}')
    assert box.call("finish_project_note", '{"number": 1}').startswith("error")
    assert "never stored" in box.call("project_note", '{"note": "the api key is abc"}')


def test_list_is_newest_first(box):
    assert box.call("list_projects", "{}").startswith("radar, last touched")


def test_empty_repository_and_unpushed(tmp_path, box):
    p = tmp_path / "home" / "fresh"
    p.mkdir()
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    assert "No commits yet" in describe(box.projects.status(p))
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    q = make(tmp_path / "home" / "pushed", remote=str(bare))
    g(q, "push", "-q", "-u", "origin", "main")
    g(q, "commit", "-q", "--allow-empty", "-m", "Second")
    s = box.projects.status(q)
    assert s["unpushed"] == 1 and s["unsaved"] == 0 and s["todos"] == 1 and "Everything is committed" in describe(s)


def test_new_project_is_found_later(box, home):
    box.projects.folders()
    make(home / "code" / "basera")
    box.projects._looked -= 60
    assert box.projects.find("basera").name == "basera"


def test_ago():
    now = datetime(2026, 12, 27, 14)
    assert ago(datetime(2026, 12, 27, 9, 5), now) == "today at 9:05 AM" and ago(datetime(2026, 12, 26, 23), now) == "yesterday"
    assert ago(datetime(2026, 12, 20), now) == "7 days ago" and ago(datetime(2026, 5, 2), now) == "in May 2026"


def test_titles_with_markup(tmp_path):
    assert names(make(tmp_path / "x", "![logo](a.png)\n# **Alibi**: proof for agents\n")) == ["x", "Alibi"]
