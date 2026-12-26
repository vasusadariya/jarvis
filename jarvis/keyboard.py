"""Writing for the user: into a field on the current Chrome page, or into the app in front. Never sends anything."""
import json
import time
from pathlib import Path

from . import chrome
from .mac import ToolError, run

# Finds the field, refuses secret ones, writes the text the way a person would and checks that it arrived.
TYPE_JS = r"""((text, want, replace, search) => {
  const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase(), w = norm(want).replace(/\b(the|box|field|input|bar)\b/g, '').trim();
  const kinds = 'input:not([type]), input[type=text], input[type=search], input[type=email], input[type=url], input[type=tel], input[type=number], input[type=password], textarea, [contenteditable=""], [contenteditable=true], [contenteditable=plaintext-only]';
  const label = e => [e.labels && [...e.labels].map(l => l.innerText).join(' '), e.getAttribute('aria-label'), e.placeholder, e.getAttribute('data-placeholder'), e.getAttribute('aria-placeholder'),
    e.title, e.name, e.id].filter(Boolean).join(' ');
  const secret = e => e.type === 'password' || /^cc-|one-time-code|password/.test(e.autocomplete || '') || /passw|passcode|\bpin\b|otp|cvv|cvc|card.?num|cardnumber|secret|aadhaar|\bssn\b/i.test(label(e));
  const isSearch = e => e.type === 'search' || e.getAttribute('role') === 'searchbox' || !!e.closest('[role=search]') || /^(q|query|search|search_query|k)$/i.test(e.name || '') || /^search\b/i.test(e.placeholder || e.getAttribute('aria-label') || '');
  const all = [...document.querySelectorAll(kinds)].filter(e => { const r = e.getBoundingClientRect(); return r.width > 20 && r.height > 8 && !e.disabled && !e.readOnly && getComputedStyle(e).visibility !== 'hidden'; });
  if (!all.length) return JSON.stringify({error: 'none'});
  const active = all.find(e => e === document.activeElement || e.contains(document.activeElement));
  let e = null;
  if (w) {
    let top = 0;
    for (const f of all) { const l = norm(label(f)), s = l === w ? 3 : l.includes(w) ? 2 : w.split(' ').every(x => l.includes(x)) ? 1 : 0; if (s > top) { e = f; top = s; } }
    if (!e && /search/.test(w)) e = all.find(isSearch);
    if (!e && /^(reply|message|body|comment|answer|text)$/.test(w)) e = active || all.filter(f => f.tagName !== 'INPUT').sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
  } else {
    const long = all.filter(f => f.tagName !== 'INPUT');
    e = search ? all.find(isSearch) || active : active || (long.length ? long.sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0] : all.length === 1 ? all[0] : null);
  }
  if (!e) return JSON.stringify({error: 'which', fields: all.filter(f => !secret(f)).map(f => norm(f.labels && f.labels[0] ? f.labels[0].innerText : f.getAttribute('aria-label') || f.placeholder || f.name)).filter(Boolean).slice(0, 8)});
  if (secret(e)) return JSON.stringify({error: 'secret'});
  const had = document.activeElement === e || e.contains(document.activeElement);
  e.scrollIntoView({block: 'center'}); e.focus();
  const name = (e.labels && e.labels[0] ? e.labels[0].innerText : e.getAttribute('aria-label') || e.placeholder || '').trim().replace(/\s+/g, ' ').slice(0, 40), find = isSearch(e);
  if (e.isContentEditable) {
    const s = getSelection(), r = document.createRange();
    if (replace) { r.selectNodeContents(e); s.removeAllRanges(); s.addRange(r); }
    else if (!had || !s.rangeCount || !e.contains(s.anchorNode)) { r.selectNodeContents(e); r.collapse(true); s.removeAllRanges(); s.addRange(r); }   // above a signature or quoted mail
    document.execCommand('insertText', false, text);
    const flat = x => x.replace(/\s+/g, '');
    if (!flat(e.innerText).includes(flat(text))) return JSON.stringify({error: 'refused'});
  } else {
    const set = Object.getOwnPropertyDescriptor(e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, 'value').set;
    const old = replace || find ? '' : e.value, value = old + (old && !/\s$/.test(old) ? ' ' : '') + (e.tagName === 'INPUT' ? text.replace(/\s*\n\s*/g, ' ') : text);
    set.call(e, value);   // the setter the page's own framework listens to
    e.dispatchEvent(new InputEvent('input', {bubbles: true, data: text, inputType: 'insertText'})); e.dispatchEvent(new Event('change', {bubbles: true}));
    if (e.value !== value) return JSON.stringify({error: 'refused'});
  }
  let sent = false;
  if (search && find && !e.isContentEditable) {
    sent = true;
    const k = {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true};
    if (e.dispatchEvent(new KeyboardEvent('keydown', k)) && e.form) setTimeout(() => e.form.isConnected && e.form.requestSubmit(), 50);
    e.dispatchEvent(new KeyboardEvent('keyup', k));
  }
  return JSON.stringify({field: name, sent});
})(%s, %s, %s, %s)"""


def into_page(text, field="", replace=False, search=False):
    code = TYPE_JS % tuple(json.dumps(x) for x in (text, field, bool(replace), bool(search)))
    try:
        out = json.loads(chrome.page_js(code) or "{}")
    except ValueError:
        out = {}
    error = out.get("error", "" if "sent" in out else "refused")
    if error == "secret":
        raise ToolError("that is a password, code or card field. The user must fill it in themselves")
    if error == "which":
        raise ToolError(f"there are several fields. Ask which one: {', '.join(out['fields']) or 'they have no names'}")
    if error:
        raise ToolError({"none": "there is no field to type in on this page",
                         "refused": "this page does not accept typing from me"}[error])
    where = f"the '{out['field']}' field" if out["field"] else "the page"
    if out["sent"]:
        return f"searched for '{text}'"
    return f"typed into {where}. Nothing was sent: the user must check it and press Send or Enter themselves"


def front_app():
    """Name of the app in front, or None if macOS will not say."""
    try:
        path = run("osascript", "-e", 'tell application "System Events" to POSIX path of (application file of first '
                   "application process whose frontmost is true)", timeout=6)
    except ToolError:
        return None
    return Path(path.rstrip("/")).stem


def into_app(text, app):
    """Paste into the app in front, then put the old clipboard text back."""
    before = run("pbpaste")
    run("pbcopy", text=text)
    try:
        run("osascript", "-e", 'tell application "System Events" to keystroke "v" using command down', timeout=6)
    except ToolError as e:
        if any(x in str(e) for x in ("1002", "-25211", "-1743", "not allowed", "Not auth")):
            raise ToolError("macOS has not allowed typing. The user must turn on their terminal app in System Settings, Privacy "
                            "and Security, Accessibility") from None
        raise
    finally:
        time.sleep(0.5)  # the app reads the clipboard a moment after the keystroke
        run("pbcopy", text=before)
    return f"typed into {app}. Nothing was sent: the user must check it and press Send or Enter themselves"
