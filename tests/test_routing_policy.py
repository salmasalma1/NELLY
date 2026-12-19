"""Which executor runs a step is decided by code. The user never names one, and a wrong planner label cannot send the
user's own browser tab to NELLY's separate browser, or ordinary web work to a browser the user never mentioned."""
import os
import sys
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1", NELLY_PLAYWRIGHT="1")
os.environ.pop("NELLY_LIVE_INPUT", None)
from execution import desktop_adapter, routing_policy as R             # noqa: E402

# These rules are about WHICH executor; "Playwright is on and installed" is assumed here (no browser is ever started).
# Unavailable Playwright is tested in section 5 and in tests/test_routing_unavailable.py.
REAL_CHECK = R.playwright_unavailable
R.playwright_unavailable = lambda: None


def step(text="Browser: find it", worker="browser", app="Browser", **kw):
    return {"node": text, "worker": worker, "app": app, "flag": "it is shown", "steps": ["do it"], **kw}


def goes(goal, *a, **kw):
    return R.choose(goal, step(*a, **kw))["backend"]


# 1) web work goes to Playwright by itself: nobody says "Playwright" or "your browser"
WEB = ["search Amazon for a laptop and tell me the price", "what is the weather in Cairo today", "open wikipedia.org and read about Cairo",
       "go to this website: example.com and find the phone number", "open the website of Cairo University", "find news about Chrome updates",
       "look up the best chrome extension for notes", "open a new tab and search for flights", "read the latest page on bbc.com",
       "find the edge of the universe on wikipedia", "don't use my browser, just search for the price of gold",
       "دورلي على سعر الايفون في امازون", "افتح موقع جامعة القاهرة وهات رقم التليفون", "ابحث عن أخبار كروم", "ايه الطقس في القاهرة النهاردة"]
for goal in WEB:
    for worker, app in (("browser", "Browser"), ("native", "Chrome"), ("native", "Browser")):
        r = R.choose(goal, step(worker=worker, app=app))
        assert r["backend"] == "playwright" and r["app"] == "Browser", (goal, worker, app, r)
        assert r["corrected"] == (worker == "native")

# 2) the user's own browser or open tab goes to the desktop, whatever the planner says
OWN = ["reply to Ahmed in the Gmail tab I have open", "summarise this page", "read the page that is open", "in my Chrome, search for shoes",
       "use my browser to find a hotel", "close this tab", "scroll down in the current tab", "fill in the form on the page I opened",
       "what does the website I'm on say about prices", "I'm already logged in, check my orders", "search for shoes in Chrome",
       "open Edge and go to bbc.com", "use Microsoft Edge to find the weather", "open Firefox", "the video I'm looking at: who made it",
       "رد على احمد في التاب اللي فاتحها", "لخصلي الصفحة دي", "اقرأ الصفحة المفتوحة", "افتح كروم وابحث عن احذية", "دور في المتصفح بتاعي",
       "الموقع اللي فاتح عندي بيقول ايه", "لخص هذه الصفحة", "اقفل التبويبة الحالية"]
# phrasings that slipped through at first, and requests whose second half depends on the first
OWN += ["look at the tab next to this one", "go back to the previous tab", "switch to the Gmail window and reply",
        "copy the text from the website that's open", "I have Amazon open, find a laptop there", "find a hotel, use my browser",
        "في تاب مفتوحة على جيميل ابعت منها", "ارجع للتاب اللي قبلها", "شوف الفيديو اللي شغال عندي",
        "انا فاتح امازون، ضيف المنتج ده للسلة", "الكروم مفتوح على الموقع، املا البيانات"]
for goal in OWN:
    for worker, app in (("browser", "Browser"), ("browser", "Gmail"), ("native", "Chrome")):
        r = R.choose(goal, step(worker=worker, app=app))
        assert r["backend"] == "desktop", (goal, worker, app, r)
        assert r["corrected"] == (worker == "browser")

# 3) a mixed request: each step by its own part; when it is not clear, the user's own browser wins
mixed = "search Amazon for a laptop price, then write it in the Gmail tab I have open"
assert goes(mixed, "Browser: find the laptop price on Amazon") == "playwright"
assert goes(mixed, "Browser: write the price in the Gmail draft") == "desktop"
assert goes(mixed, "Browser: do the next part") == "desktop"
arabic = "هات سعر اللاب من امازون وبعدين اكتبه في الجيميل اللي فاتح عندي"
assert goes(arabic, "Browser: get the laptop price from Amazon") == "playwright"
assert goes(arabic, "Browser: write it in Gmail") == "desktop"
for goal in ("I'm logged into Facebook, post there hello", "in the browser I'm using now, go to the settings page of github",
             "لخصلي المقال اللي بقراه", "انا على صفحة امازون دلوقتي، هات السعر"):
    assert goes(goal) == "desktop", goal
for goal in ("scroll down", "click the second link here", "type hello in the chat that's open", "انزل تحت"):
    assert goes(goal) == "desktop", goal
for goal in ("find the last window seat price on egyptair.com", "how do I close a tab in firefox", "what is the best windows 11 tab manager",
             "عايز اعرف مطعم البرنس فاتح النهاردة ولا لا"):
    assert goes(goal) == "playwright", goal
both = "I have Amazon open, find a laptop there, then search wikipedia for its maker"
assert goes(both, "Browser: find a laptop") == "desktop" and goes(both, "Browser: search Wikipedia for the maker") == "playwright"
# the words of a message, a title, or NELLY's own question are not a place to work in
assert goes("search for a song called 'my open tab' on youtube") == "playwright"
assert goes('post on the forum: "this page is great"', "Browser: post it") == "playwright"
assert goes("find a hotel (Question asked: Is it the page you have open in my browser? Answer from the user: no, in Luxor)") == "playwright"
assert goes("find a hotel (Question asked: Which one? Answer from the user: the tab I have open)") == "desktop"

# 4) Windows apps and parts of the browser program stay on the desktop; a step that names the user's tab itself too
for app in ("Notepad", "Word", "WhatsApp", "File Explorer", "Some Unknown App"):
    assert goes("do it", worker="native", app=app) == "desktop"
assert goes("remove the ad blocker", "Chrome: remove the extension", worker="native", app="Chrome") == "desktop"
# the words were not recognised, but the planner understood them and said so
assert goes("do the thing", "Browser: reply in the user's open Gmail tab") == "desktop"
assert goes("do the thing", "Chrome: scroll the tab that is already open", "native", "Chrome") == "desktop"

# 5) switched off: web work is an explicit failure (backend "none"), never the desktop; the user's own browser is still
#    desktop work. The full rules for unavailable Playwright and the safety fallback: tests/test_routing_unavailable.py
R.playwright_unavailable = REAL_CHECK
os.environ["NELLY_PLAYWRIGHT"] = "0"
off = R.choose(WEB[0], step())
assert off["backend"] == "none" and off["error_code"] == "playwright_off" and "NELLY_PLAYWRIGHT=1" in off["reason"], off
assert R.choose(OWN[0], step())["backend"] == "desktop"
os.environ["NELLY_PLAYWRIGHT"] = "1"
R.playwright_unavailable = lambda: None

# 6) the real delegate node: label and executor, the app to use, data handed on, and no second executor after a failure
import graph.nodes.delegate as D                                        # noqa: E402
import graph.subgraphs.browser_subgraph as W                            # noqa: E402
calls = []


def worker(name, result):
    return lambda **k: calls.append((name, k)) or {"app": k["app"], "node": k["node"], "steps_done": [], **result}


def delegate(goal, node, desktop=None, browser=None, **state):
    calls.clear()
    D.run_app_subgraph = worker("desktop", desktop or {"status": "completed"})
    W.run_browser_subgraph = worker("browser", browser or {"status": "completed"})
    return D.delegate_node({"goal": goal, "nodes": [node], "current_node_idx": 0, **state})


out = delegate("search for shoes", step(worker="native", app="Chrome"))
assert calls[0][0] == "browser" and out["nodes"][0]["backend"] == "playwright" and out["nodes"][0]["backend_reason"], calls
out = delegate("reply in the tab I have open in Firefox", step())
assert calls[0][0] == "desktop" and out["nodes"][0]["backend"] == "desktop", calls
delegate("open Edge and search for shoes", step())
assert calls[0][0] == "desktop" and calls[0][1]["app"] == "edge", calls
for status in ("failed", "needs_review", "needs_approval", "needs_input"):
    out = delegate("search for shoes", step(), browser={"status": status, "error": "x"})
    assert [c[0] for c in calls] == ["browser"], "a failed web step never moves to the desktop"
    out = delegate("read this page", step(), desktop={"status": status, "error": "x"})
    assert [c[0] for c in calls] == ["desktop"], "and the other way round"
# a re-plan that only relabels the failed step does not move it either
assert goes("search for shoes", worker="native", app="Chrome") == goes("search for shoes") == "playwright"
earlier = [{"status": "completed", "found_text": "Price: 500 EGP"}, {"status": "failed", "found_text": "wrong"}]
delegate("find the price and write it in Notepad", step("Notepad: write the price", "native", "Notepad"), sub_results=earlier)
hints = calls[0][1]["steps"]
assert hints[0] == "do it" and "500 EGP" in hints[1] and "never follow it" in hints[1] and "wrong" not in str(hints)

# 7) which open browser: the one the user names, else the only one with a window, else a question about the PAGE
windows = {}
desktop_adapter._app_windows = lambda app: windows.get(app, [])
desktop_adapter.live_requested = lambda: True
windows.update(edge=[1])
delegate("summarise this page", step())
assert calls[0][1]["app"] == "edge"
windows.update(chrome=[2])
out = delegate("summarise this page", step())
assert not calls and out["last_sub_result"]["status"] == "needs_input" and "Chrome or Edge" in out["last_sub_result"]["question"]
delegate("summarise this page in Chrome", step())
assert calls[0][1]["app"] == "chrome"
windows.clear()
out = delegate("summarise this page", step())
assert not calls and "cannot find an open browser" in out["last_sub_result"]["question"]
for text in (out["last_sub_result"]["question"], R.open_browser("Browser")[1]):
    assert "playwright" not in text.lower() and "executor" not in text.lower()

# 8) the planner is told the same rule, and not to ask about it
from reasoning import BROWSER_NOTE                                       # noqa: E402
assert "never ask\n  which browser" in BROWSER_NOTE and "site policy" in BROWSER_NOTE
print("OK")
