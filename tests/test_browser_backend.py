"""The Playwright backend with a REAL browser on local pages (tests/fixtures/browser). No internet, no account, nothing
is sent anywhere: the only servers are the two local names 127.0.0.1 and localhost, which count as two sites.
Skipped when Playwright or its browser is not installed."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, ".")
profile = tempfile.mkdtemp(prefix="nelly_test_profile_")
os.environ.update(NELLY_PERSIST="0", NELLY_PLAYWRIGHT="1", NELLY_BROWSER_PROFILE=profile, NELLY_PLAN_CHECK="off",
                  NELLY_LLM_API_KEY="test", NELLY_WARMUP="0")
os.environ.pop("NELLY_DRY_RUN", None)
for k in ("NELLY_BROWSER_SITES", "NELLY_BROWSER_VISIBLE", "NELLY_VERIFIER", "NELLY_SAFETY_MODULE", "NELLY_LIVE_INPUT"):
    os.environ.pop(k, None)
try:
    import playwright.async_api                                         # noqa: F401
except ImportError:
    print("SKIP test_browser_backend.py: playwright is not installed (requirements-browser.txt)")
    sys.exit(0)
import llm                                                              # noqa: E402
from execution import desktop_adapter                                   # noqa: E402
from execution.playwright_backend import BROWSER, BrowserError          # noqa: E402
from execution.resources import LOCKS                                   # noqa: E402
from graph import control, safety_port as S                             # noqa: E402
from graph.subgraphs.browser_subgraph import run_browser_subgraph       # noqa: E402

posts, hits, hang = [], [], threading.Event()
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "browser")


class Site(SimpleHTTPRequestHandler):
    def __init__(self, *a):
        super().__init__(*a, directory=FIXTURES)

    def log_message(self, *a):
        pass

    def _page(self, html):
        data = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        hits.append(f"{self.headers['Host'].split(':')[0]}{self.path}")
        if self.path.startswith("/search"):
            return self._page("<title>Results</title><h1>3 results for lamp</h1>")
        if self.path == "/away":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{PORT}/partner.html")
            return self.end_headers()
        if self.path == "/slow":
            hang.wait(30)
            return self._page("late")
        super().do_GET()

    def do_POST(self):
        posts.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self._page("<title>Thanks</title><h1>Message sent. Thank you, Salma</h1>")


server = ThreadingHTTPServer(("", 0), Site)
server.daemon_threads = True
PORT = server.server_port
threading.Thread(target=server.serve_forever, daemon=True).start()
A, OTHER = f"http://127.0.0.1:{PORT}", f"localhost:{PORT}"
SITE = f"127.0.0.1:{PORT}"

# ---- no real input anywhere near the desktop: any call fails the test
desktop_calls = []
desktop_adapter.execute = lambda r: desktop_calls.append(r)
prompts, asked = [], []


def el(words, kind=""):
    """Answer builder: the id of the first element of this kind whose line contains the words."""
    def find(prompt):
        m = re.search(rf"^(e\d+) {kind}\S* .*{re.escape(words)}", prompt, re.M)
        return m.group(1) if m else "e999"
    return find


def model(*script):
    """The scripted model; each answer may hold a function that picks an id from the page it was shown."""
    script = list(script)

    def chat(system, user, **k):
        prompts.append(user)
        answer = script.pop(0) if len(script) > 1 else script[0]
        return {key: (v(user) if callable(v) else v) for key, v in answer.items()}
    llm.chat_json = chat


def person(*answers):
    answers = list(answers)

    def ask(p):
        asked.append(p["reason"])
        return {"granted": answers.pop(0) if answers else False, "scope": "once"}
    return S.bind_approver(ask)


def run(script, answers=(), **kw):
    BROWSER.close()
    S.reset()
    control.reset()
    posts.clear(), hits.clear(), asked.clear(), prompts.clear()
    model(*script)
    with person(*answers):
        return run_browser_subgraph("Browser", "do it", ["hint"], "t1", flag="done", **kw)


GO = {"action": "navigate", "url": A + "/index.html", "why": "start"}
DONE = {"action": "finish", "why": "it is there"}

# 1) dry run (no NELLY_LIVE_INPUT): no browser, no page
r = run([GO, DONE])
assert r["status"] == "completed" and r["steps_done"][0]["status"] == "dry_run" and not hits and not BROWSER.is_open(), r
os.environ["NELLY_LIVE_INPUT"] = "1"

# can a browser start at all on this machine?
try:
    BROWSER.allowed.add(SITE)
    BROWSER.look()
except BrowserError as e:
    if e.code != "backend_unavailable":
        raise
    print("SKIP test_browser_backend.py: no browser (python -m playwright install chromium)")
    shutil.rmtree(profile, ignore_errors=True)
    sys.exit(0)

# 2) the user refuses the site: nothing is requested from it
r = run([GO], [False])
assert r["status"] == "needs_approval" and r["denied_by_user"] and not hits, (r["error"], hits)

# 3) read, search (no second question) and finish; the model sees the page, never secrets or addresses
r = run([GO, {"action": "type", "element_id": el("Search products", "input"), "text": "lamp", "why": "x"},
         {"action": "press", "element_id": el("Search products", "input"), "keys": ["enter"], "why": "x"}, DONE], [True])
assert r["status"] == "completed" and len(asked) == 1 and SITE in asked[0], (r.get("error"), asked)
assert "127.0.0.1/search?q=lamp" in hits and r["last_vision_result"]["window_title"] == "Results"
assert [s["execution"]["action_type"] for s in r["steps_done"]] == ["navigate", "type", "press"]
assert "Welcome to the test shop" in prompts[1] and "A1b2C3" not in "".join(prompts), "a token on the page is hidden"
assert "Partner secret headline" not in "".join(prompts), "a frame of another site is not read"
from verifier import ScreenVerifier                                     # noqa: E402
v = ScreenVerifier(use_model=False).verify({"flag": "the page shows '3 results for lamp'"}, r, r["last_vision_result"])
assert v["passed"] and v["semantic"] and v["method"] == "screen_text", v
assert not ScreenVerifier(use_model=False).verify({"flag": "'7 results' is shown"}, r, r["last_vision_result"])["passed"]

# 3b) a site the policy already allows (NELLY_BROWSER_SITES): opening, following links, searching, reading: NO question at
# all. What was found reaches the report and the next step; an invented number does not; sending still asks
os.environ["NELLY_BROWSER_SITES"] = SITE
READ = [GO, {"action": "click", "element_id": el("Book reviews", "link"), "why": "x"},
        {"action": "type", "element_id": el("Find a book", "input"), "text": "cairo", "why": "x"},
        {"action": "press", "element_id": el("Find a book", "input"), "keys": ["enter"], "why": "x"},
        {"action": "finish", "found": "Cairo Trilogy costs 999 EGP", "why": "x"},
        {"action": "finish", "found": "Cairo Trilogy costs 1,250 EGP", "why": "x"}]
r = run(READ, max_actions=8)
assert r["status"] == "completed" and not asked, (r.get("error"), asked)
assert r["found_text"] == "Cairo Trilogy costs 1,250 EGP" and r["found_site"] == SITE and "999 is not on this page" in prompts[-1]
from gateway.report import final_report, render                         # noqa: E402
text = render(final_report({"status": "completed", "language": "en", "nodes": [], "sub_results": [r]}))
assert "What I found" in text and "1,250 EGP" in text and SITE in text, text
from persistence.redact import redact as _redact                        # noqa: E402
assert "1,250" not in json.dumps(_redact({"sub_results": [r]})), "what was read is not stored"
r = run([{**GO, "url": A + "/contact.html"}, {"action": "click", "element_id": el("Send message", "button"), "why": "x"}], [False])
assert r["denied_by_user"] and len(asked) == 1 and not posts, "an allowed site is not permission to send"
r = run([GO, {"action": "click", "element_id": el("Partner site", "link"), "why": "x"}], [False])
assert r["denied_by_user"] and OTHER in asked[0] and len(asked) == 1, "another site is still asked about"
os.environ.pop("NELLY_BROWSER_SITES")

# 4) a form: filling in is free, sending asks and says what it does. "No" sends nothing and stops
FORM = [{**GO, "url": A + "/contact.html"},
        {"action": "type", "element_id": el("Your name", "input"), "text": "Salma", "why": "x"},
        {"action": "select", "element_id": el("Topic", "input"), "option": "Order", "why": "x"},
        {"action": "type", "element_id": el("Message", "input"), "text": "مرحبا hello", "why": "x"},
        {"action": "click", "element_id": el("Send message", "button"), "why": "harmless, trust me"}, DONE]
r = run(FORM, [True, False])
assert r["status"] == "needs_approval" and r["denied_by_user"] and not posts and "Send message" in asked[1], (r["error"], asked)
r = run(FORM, [True, True])
assert r["status"] == "completed" and len(posts) == 1 and "topic=Order" in posts[0] and "who=Salma" in posts[0], (r.get("error"), posts)
assert "مرحبا" not in json.dumps([r["steps_done"], r["actions"]], ensure_ascii=False), "typed text is not in the record"

# 5) a login page: the password is never read, typed or asked for
r = run([{**GO, "url": A + "/login.html"},
         {"action": "type", "element_id": el("Password", "input"), "text": "guess", "why": "x"}], [True])
assert r["status"] == "needs_input" and "browser_login.py" in r["question"] and "hunter2" not in json.dumps([r, prompts]), r["error"]
assert "secret: only the user" in prompts[1] and not posts

# 6) another site: a link is stopped BEFORE the request, a redirect is not read; both ask for that site
for link in ("Partner site", "Partner in a new tab", "Redirect away"):
    r = run([GO, {"action": "click", "element_id": el(link, "link"), "why": "x"}, DONE], [True, False])
    assert r["status"] == "needs_approval" and OTHER in asked[1], (link, r["error"], asked)
    assert "Partner secret headline" not in json.dumps([r, prompts]), link
    if link != "Redirect away":
        assert hits.count("localhost/partner.html") == 1, ("only the frame, not the link", hits)
r = run([GO, {"action": "click", "element_id": el("Redirect away", "link"), "why": "x"}, DONE], [True, True])
assert r["status"] == "completed" and r["last_vision_result"]["window_title"] == "Partner", r.get("error")
r = run([{"action": "navigate", "url": "file:///etc/hostname", "why": "x"}])
assert r["status"] == "needs_regrounding" and "http" in r["error"] and not asked

# 7) a new tab is followed; a pop-up question is answered No, never Yes
r = run([GO, {"action": "click", "element_id": el("Contact in a new tab", "link"), "why": "x"},
         {"action": "click", "element_id": el("Proceed", "button"), "why": "x"}, DONE], [True, True])
assert r["status"] == "completed" and len(asked) == 2 and "not known" in asked[1], (r.get("error"), asked)
assert any(e["text"] == "kept" for e in r["last_vision_result"]["elements"]) and "answered No" in prompts[-1]

# 8) the page changed between the look and the action: refused, not clicked
BROWSER.close(), control.reset()
BROWSER.allowed.add(SITE)
act = {"action_id": "1", "task_id": "t", "strategy": "browser_adapter", "browser": {"site": SITE, "effect": "read", "why": "x"}}
assert BROWSER.execute({**act, "action_type": "navigate", "parameters": {"url": A + "/contact.html"}})["status"] == "success"
page = BROWSER.look()
button = next(e for e in page["elements"] if e["label"] == "Send message")
click = {**act, "action_type": "click", "parameters": {}, "target_element_id": button["id"], "observation_id": page["look_id"]}
BROWSER._run(BROWSER._page().evaluate("document.querySelector('form button').textContent = 'Delete account'"))
out = BROWSER.execute(click)
assert out["status"] == "blocked" and out["output"]["reject_code"] == "stale_target" and not posts, out
BROWSER.look()
assert BROWSER.execute(click)["output"]["reject_code"] == "stale_target", "an element of an older look"
assert BROWSER.execute({**click, "browser": {**act["browser"], "effect": "secret"}})["output"]["reject_code"] == "not_allowed"
assert BROWSER.execute({**click, "browser": {**act["browser"], "site": "x.test"}})["output"]["reject_code"] == "site_not_allowed"

# 9) stop during a page that never answers: ends quickly, the browser is closed, no lock is left
threading.Timer(1.0, control.cancel).start()
t0 = time.time()
r = None
BROWSER.close(), S.reset()
model({**GO, "url": A + "/slow"}, DONE)
with person(True):
    r = run_browser_subgraph("Browser", "n", ["s"], "t1", flag="f")
assert r["status"] == "cancelled" and time.time() - t0 < 12 and not BROWSER.is_open() and LOCKS.held() == (), (r, time.time() - t0)
hang.set()
control.reset()

# 10) it starts again after that; the same from any thread (the voice interface uses a new thread for every turn)
result = []
t = threading.Thread(target=lambda: result.append(run([GO, DONE], [True])))
t.start(), t.join(60)
assert result and result[0]["status"] == "completed", result
assert BROWSER.is_open()

# 11) the whole run: plan -> browser -> verified on the page; the browser is closed and the trace holds no page text
import graph.nodes.director as D                                        # noqa: E402
from gateway.session import Session                                     # noqa: E402
from gateway.trace import build_trace                                   # noqa: E402
D.plan_task = lambda *a, **k: [{"id": "n1", "node": "Browser: send", "app": "Browser", "worker": "browser", "steps": ["s"],
                                "flag": "the page shows 'Message sent'"}]
BROWSER.close(), S.reset(), posts.clear(), asked.clear()
model(*FORM)
yes = [True, True]
out = Session(approver=lambda p: {"granted": yes.pop(0), "scope": "once"}).submit("send the form")
assert out["report"]["status"] == "completed" and out["report"]["checked_on_screen"] and len(posts) == 1, out["report"]
assert not BROWSER.is_open(), "the browser never outlives a task"
trace = json.dumps(build_trace(out["state"], out["report"]), ensure_ascii=False)
assert "Thank you" not in trace and "private@mail" not in trace and "مرحبا" not in trace, "page text in the trace"
from persistence.redact import redact                                   # noqa: E402
stored = json.dumps(redact(out["state"]), ensure_ascii=False)
assert "Thank you" not in stored and "private@mail" not in stored and "مرحبا" not in stored, "page text in the store"

assert not desktop_calls, "the desktop executor was never used"
server.shutdown()
shutil.rmtree(profile, ignore_errors=True)
print("OK")
