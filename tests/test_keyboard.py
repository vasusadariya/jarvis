import json
import shutil

import pytest

from jarvis import chrome, keyboard, tools
from jarvis.mac import ToolError, run
from jarvis.tools import Toolbox

PAGE = """<form role=search onsubmit="document.title='searched '+q.value;return false"><input name=q placeholder="Search"></form>
<label>Subject <input id=subject value="Re: plan"></label><label>Your password <input type=password></label>
<input placeholder="Card number"><input placeholder="Enter OTP"><textarea placeholder="Notes" rows=2 cols=20></textarea>
<div id=body contenteditable=true aria-label="Message body" style="width:600px;height:300px"><div><br></div><div>-- Vasu</div></div>
<form id=send onsubmit="document.title='SENT';return false"><input aria-label="Reply name"><button>Send</button></form>
<script>window.seen=[];document.addEventListener('input',e=>seen.push(e.target.id||e.target.placeholder))</script>"""


@pytest.fixture(scope="module")
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    if not shutil.which("google-chrome"):
        pytest.skip("no browser here")
    with sync.sync_playwright() as p:
        b = p.chromium.launch(executable_path=shutil.which("google-chrome"))
        yield b
        b.close()


@pytest.fixture
def page(browser, monkeypatch):
    pg = browser.new_page()
    pg.set_content(PAGE)
    monkeypatch.setattr(chrome, "page_js", lambda code, tab=None: pg.evaluate(code))
    yield pg
    pg.close()


def test_message_goes_above_the_signature_and_is_not_sent(page):
    out = keyboard.into_page("I'll join at 5.\nSee you \"there\".", "message")
    text = page.inner_text("#body")
    assert text.index("I'll join at 5.") < text.index('See you "there".') < text.index("-- Vasu")
    assert "Nothing was sent" in out and page.title() == "" and "body" in page.evaluate("seen")


def test_named_field_adds_or_replaces(page):
    keyboard.into_page("Friday", "the subject field")
    assert page.input_value("#subject") == "Re: plan Friday"
    keyboard.into_page("New plan", "subject", replace=True)
    assert page.input_value("#subject") == "New plan" and "subject" in page.evaluate("seen")


def test_cursor_decides_when_no_field_is_named(page):
    page.focus("textarea")
    keyboard.into_page("milk")
    assert page.input_value("textarea") == "milk"


def test_only_search_boxes_are_submitted(page):
    assert keyboard.into_page("red shoes", search=True) == "searched for 'red shoes'"
    page.wait_for_timeout(200)
    assert page.title() == "searched red shoes"
    keyboard.into_page("Vasu", "reply name", search=True)
    page.wait_for_timeout(200)
    assert page.title() == "searched red shoes"  # the other form was filled in but not sent


@pytest.mark.parametrize("field", ["password", "card number", "OTP"])
def test_secret_fields_are_refused(page, field):
    with pytest.raises(ToolError, match="themselves"):
        keyboard.into_page("hello", field)
    assert page.evaluate("seen") == []


def test_unknown_field_and_empty_page(page):
    with pytest.raises(ToolError, match="which one: .*subject"):
        keyboard.into_page("x", "address")
    page.set_content("<p>nothing</p>")
    with pytest.raises(ToolError, match="no field"):
        keyboard.into_page("x")


@pytest.fixture
def mac(monkeypatch):
    s = {"front": "Notes", "clip": "old", "pasted": [], "opened": [], "deny": False}

    def fake(*a, timeout=10, text=None):
        if a[0] == "pbpaste":
            return s["clip"]
        if a[0] == "pbcopy":
            s["clip"] = text
        elif a[0] == "open":
            s["opened"].append(a[-1])
        elif "keystroke" in a[-1]:
            if s["deny"]:
                raise ToolError("osascript is not allowed to send keystrokes. (1002)")
            s["pasted"].append(s["clip"])
        return ""
    monkeypatch.setattr(keyboard, "run", fake)
    monkeypatch.setattr(tools, "run", fake)
    monkeypatch.setattr(keyboard, "front_app", lambda: s["front"])
    monkeypatch.setattr(keyboard.time, "sleep", lambda x: None)
    monkeypatch.setattr(tools, "installed_apps", lambda: ["Notes", "WhatsApp", "Terminal", "Google Chrome", "Visual Studio Code"])
    monkeypatch.setattr(tools, "own_app", lambda: {"Visual Studio Code"})
    monkeypatch.setattr(keyboard, "into_page", lambda *a: f"page {a}")
    return s


def call(**a):
    return Toolbox().call("type_text", json.dumps(a))


def test_app_typing_restores_the_clipboard(mac):
    assert "typed into Notes" in call(text="héllo\nworld\n", app="notes")
    assert mac["pasted"] == ["héllo\nworld"] and mac["clip"] == "old" and mac["opened"] == ["Notes"]


def test_front_app_or_page(mac):
    assert "typed into Notes" in call(text="x") and mac["opened"] == []
    assert call(text="x", field="subject").startswith("page")
    mac["front"] = "Google Chrome"
    assert call(text="x").startswith("page")


@pytest.mark.parametrize("app", ["Terminal", "Visual Studio Code"])
def test_never_types_into_a_command_line(mac, app):
    assert call(text="rm -rf /", app=app).startswith("error")
    mac["front"] = app
    assert call(text="rm -rf /").startswith("error") and mac["pasted"] == []


def test_wrong_app_in_front_secrets_and_permission(mac):
    assert "did not come to the front" in call(text="x", app="whatsapp") and mac["pasted"] == []
    assert "not typed" in call(text="my password is tiger")
    mac["deny"] = True
    assert "Accessibility" in call(text="x") and mac["clip"] == "old"


def test_after_reading_a_page_typing_needs_a_yes(mac):
    t = Toolbox()
    t.read = True
    assert t.call("type_text", '{"text": "I agree"}').startswith("waiting") and mac["pasted"] == []
    assert "I agree" in t.question() and "typed into Notes" in t.confirm("yes").replace("Typed", "typed")


def test_run_passes_input():
    assert run("cat", text="grüße") == "grüße"
