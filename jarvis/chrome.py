"""Control of the user's Chrome tabs through Apple's scripting interface."""
import json
import re

from .hud import bus
from .mac import ToolError, run

APP = "Google Chrome"

# JavaScript for Automation. Incognito windows and Jarvis's own display are never touched.
SCRIPT = r"""
function run(argv) {
  const q = JSON.parse(argv[0]);
  const chrome = Application(q.app);
  if (!chrome.running()) return JSON.stringify({error: 'closed'});
  const hud = u => !!q.hud && (u || '').indexOf(q.hud) === 0;
  const wins = chrome.windows().filter(w => {
    try { return w.mode() !== 'incognito'; } catch (e) { return false; }
  });
  if (q.do === 'hud') {
    wins.filter(w => hud(w.activeTab().url())).forEach(w => { w.minimized = q.minimized; });
    return '{}';
  }
  const mine = wins.filter(w => { try { return !hud(w.activeTab().url()); } catch (e) { return false; } });
  if (!mine.length) return JSON.stringify({error: 'closed'});
  if (q.do === 'list') {
    const out = [];
    mine.forEach((w, front) => {
      const active = w.activeTabIndex();
      w.tabs().forEach((t, i) => out.push({win: String(w.id()), index: i, title: t.title(), url: t.url(),
                                           active: i + 1 === active, front: front === 0}));
    });
    return JSON.stringify({tabs: out});
  }
  const w = mine.find(x => String(x.id()) === q.win);
  if (!w) return JSON.stringify({error: 'gone'});
  const t = w.tabs()[q.index];
  if (!t || (q.url && t.url() !== q.url)) return JSON.stringify({error: 'gone'});
  switch (q.do) {
    case 'show': w.activeTabIndex = q.index + 1; w.index = 1; chrome.activate(); break;
    case 'close': t.close(); break;
    case 'back': t.goBack(); break;
    case 'forward': t.goForward(); break;
    case 'reload': t.reload(); break;
    case 'js': return JSON.stringify({value: t.execute({javascript: q.code})});
  }
  return '{}';
}
"""

READ_JS = r"""(() => {
  const seen = new Set(), links = [];
  for (const a of document.querySelectorAll('a[href]')) {
    const t = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
    if (t.length < 3 || t.length > 90 || seen.has(t) || !a.getClientRects().length) continue;
    seen.add(t); links.push(t);
    if (links.length >= 40) break;
  }
  const main = document.querySelector('main, article, [role=main]');
  const text = ((main && main.innerText.length > 400 ? main : document.body).innerText || '').replace(/\n{3,}/g, '\n\n');
  return JSON.stringify({title: document.title, text: text.slice(0, 7000), links});
})()"""

# Finds the best visible match, marks it and reports what it is. A second call clicks it.
FIND_JS = r"""(want => {
  const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase(), w = norm(want);
  let best = null, score = 0;
  document.querySelectorAll('[data-jarvis]').forEach(e => e.removeAttribute('data-jarvis'));
  for (const e of document.querySelectorAll('a[href], button, [role=button], [role=tab], [role=link], summary, input[type=submit], input[type=button]')) {
    if (!e.getClientRects().length || e.disabled) continue;
    const t = norm(e.innerText || e.value || e.getAttribute('aria-label') || e.title);
    if (!t) continue;
    const s = t === w ? 3 : t.startsWith(w) ? 2 + w.length / t.length : t.includes(w) ? 1 + w.length / t.length : 0;
    if (s > score) { best = e; score = s; }
  }
  if (!best) return '{}';
  best.setAttribute('data-jarvis', '1');
  const link = best.tagName === 'A' && /^https?:/.test(best.href);
  return JSON.stringify({kind: link ? 'link' : 'button', text: (best.innerText || best.value || best.getAttribute('aria-label') || best.title || '').trim().replace(/\s+/g, ' ').slice(0, 80)});
})(%s)"""

CLICK_JS = r"""(() => { const e = document.querySelector('[data-jarvis]'); if (!e) return 'no';
  e.removeAttribute('data-jarvis'); e.scrollIntoView({block: 'center'}); if (e.target === '_blank') e.target = '_self'; e.click(); return 'yes'; })()"""

SCROLL_JS = r"""(where => { const m = [document.scrollingElement, ...document.querySelectorAll('main, [role=main], div')]
  .find(e => e && e.scrollHeight > e.clientHeight + 50 && (e === document.scrollingElement || /auto|scroll/.test(getComputedStyle(e).overflowY))) || document.scrollingElement;
  const page = m.clientHeight * 0.85;
  m.scrollTo({top: {down: m.scrollTop + page, up: m.scrollTop - page, top: 0, bottom: m.scrollHeight}[where], behavior: 'smooth'}); return 'yes'; })('%s')"""

MEDIA_JS = r"""(() => { const v = [...document.querySelectorAll('video, audio')].sort((a, b) => b.clientWidth - a.clientWidth)[0];
  if (!v) return 'none'; if (v.paused) { v.play(); return 'playing'; } v.pause(); return 'paused'; })()"""


def script(**q):
    try:
        out = json.loads(run("osascript", "-l", "JavaScript", "-e", SCRIPT, json.dumps({"app": APP, "hud": bus.url, **q}),
                             timeout=12) or "{}")
    except ToolError as e:
        msg = str(e)
        if "-1743" in msg or "not auth" in msg.lower():
            raise ToolError("macOS has not allowed control of Chrome. The user must allow it in System Settings, Privacy and "
                            "Security, Automation") from None
        if "JavaScript" in msg and ("turned off" in msg or "Allow" in msg):
            raise ToolError("Chrome does not allow this yet. The user must turn on 'Allow JavaScript from Apple Events' in "
                            "Chrome's menu under View, Developer") from None
        raise
    except ValueError:
        raise ToolError("Chrome sent an unexpected reply") from None
    if out.get("error"):
        raise ToolError({"closed": "Chrome has no open window", "gone": "that tab has changed or closed, so nothing was done"}[out["error"]])
    return out


def tabs():
    return script(do="list")["tabs"]


def current():
    all_tabs = tabs()
    return next((t for t in all_tabs if t["active"] and t["front"]), all_tabs[0])


def act(action, tab, **more):
    return script(do=action, win=tab["win"], index=tab["index"], url=tab["url"], **more)


def page_js(code, tab=None):
    return act("js", tab or current(), code=code).get("value")


def find_tab(said, all_tabs):
    """Match 'the github tab' to a tab by title or address. The best share of matching words wins."""
    want = [w for w in re.findall(r"[a-z0-9]+", said.lower()) if w not in ("the", "tab", "page", "my", "a", "of", "one", "with")]
    best, top = None, 0
    for t in all_tabs:
        hay = (t["title"] + " " + re.sub(r"^https?://(www\.)?", "", t["url"]).split("?")[0]).lower()
        joined = re.sub(r"[^a-z0-9]", "", hay)
        score = sum(w in hay or w in joined for w in want) / len(want) if want else 0
        if want and "".join(want) in joined:
            score += 0.5
        if score > top:
            best, top = t, score
    return best if top >= 0.6 else None


def short(tab):
    """A tab title that is pleasant to hear."""
    return re.split(r"\s[-|·–—]\s", re.sub(r"^\(\d+\)\s*", "", tab["title"]).strip())[0][:60] or tab["url"].split("/")[2]
