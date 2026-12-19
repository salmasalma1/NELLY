"""Browser rules without a browser: site access and consequential actions are separate permissions, secrets are never
typed, shown or stored, and no safety module, session grant or --allow-task can skip the always-ask actions."""
import json
import os
import sys
import types
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1")
for k in ("NELLY_PLAYWRIGHT", "NELLY_BROWSER_SITES", "NELLY_BROWSER_VISIBLE", "NELLY_POLICY_MODE", "NELLY_SAFETY_MODULE"):
    os.environ.pop(k, None)
from execution import backends as B, router                             # noqa: E402
from graph import browser_policy as P, safety_port as S                 # noqa: E402

# 1) addresses
assert P.site_of("https://www.Example.com:443/a?b=1#c") == "example.com" and P.site_of("http://x.test:8080/") == "x.test:8080"
for bad in ("file:///C:/secret.txt", "javascript:alert(1)", "data:text/html,x", "chrome://settings", "about:blank", "",
            "https://", "http://[bad", "https://u:p@example.com/"):
    assert P.url_problem(bad), bad
assert P.safe_url("https://a.test/mail/me@x.com/AbCdEf0123456789AbCdEf99?token=SECRET#k") == "a.test/mail/[id]/[id]"
os.environ["NELLY_BROWSER_SITES"] = "example.com, https://docs.test/x"
assert P.listed_site("example.com") and P.listed_site("sub.example.com") and P.listed_site("docs.test")
assert not P.listed_site("notexample.com") and not P.listed_site("example.com.evil.test")
os.environ.pop("NELLY_BROWSER_SITES")

# 2) secrets
for f in ({"type": "password"}, {"editable": True, "label": "Card number"}, {"editable": True, "autocomplete": "cc-csc"},
          {"editable": True, "name": "otp_code"}, {"editable": True, "label": "كلمة المرور"}, {"editable": True, "label": "PIN"}):
    assert P.is_secret_field(f), f
for f in ({"editable": True, "label": "Email"}, {"editable": True, "label": "Shipping address"}, {"kind": "link", "label": "Forgot password?"}):
    assert not P.is_secret_field(f), f
dirty = "card 4111 1111 1111 1111 key sk-abcdefghijklmnop1234 tok A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6 order 1234567"
clean = P.scrub(dirty)
assert "4111" not in clean and "sk-abc" not in clean and "A1b2" not in clean and "order 1234567" in clean, clean

# 3) what an action does comes from page facts; unclear means asking
GET_SEARCH, POST = {"method": "get", "search": True}, {"method": "post"}


def eff(action, params=None, **facts):
    return P.effect_of(action, facts, params)[0]


assert eff("click", kind="link", label="Home", href_ok=True) == P.READ
assert eff("click", kind="button", label="Next") == P.READ
assert eff("click", kind="button", label="Search", submits=True, form=GET_SEARCH) == P.READ
for label in ("Send", "Send.", "Place order", "Buy now", "Delete account", "Save changes", "Sign up", "إرسال", "الحذف", "احفظ"):
    assert eff("click", kind="button", label=label) == P.CONSEQUENTIAL, label
assert eff("click", kind="link", label="Unsubscribe", href_ok=True) == P.CONSEQUENTIAL
assert eff("click", kind="button", label="Go", submits=True, form=POST) == P.CONSEQUENTIAL
assert eff("click", kind="button", label="Search", submits=True, form={**GET_SEARCH, "secret": True}) == P.CONSEQUENTIAL
assert eff("click", kind="button", label="Proceed") == eff("click", kind="switch", label="Wi-Fi") == P.UNKNOWN
assert eff("click", kind="link", label="Do it", href_ok=False) == P.UNKNOWN, "a link that runs a script"
assert eff("press", {"keys": ["enter"]}, editable=True, form=GET_SEARCH) == P.READ
assert eff("press", {"keys": ["enter"]}, editable=True, label="Message") == P.CONSEQUENTIAL
assert eff("press", {"keys": ["enter"]}) == eff("press", {"keys": ["delete"]}) == P.CONSEQUENTIAL
assert eff("type", editable=True, label="Name") == P.INPUT and eff("type", type="password") == P.SECRET
assert eff("teleport") == P.CONSEQUENTIAL
# on an approved site, reading and searching never ask: a link's words are not an action...
for label in ("Book reviews", "Order history", "How to delete a file in Windows 11", "Report: economy 2026", "Add-ons"):
    assert eff("click", kind="link", label=label, href_ok=True) == P.READ, label
# ...unless its short label or its address does something
for label in ("Delete account", "Log out", "Confirm", "Buy now", "تسجيل الخروج"):
    assert eff("click", kind="link", label=label, href_ok=True) == P.CONSEQUENTIAL, label
assert eff("click", kind="link", label="Next", href_ok=True, href_acts=True) == P.CONSEQUENTIAL
for url, acts in (("https://a.test/logout", True), ("https://a.test/x?action=delete&id=1", True), ("https://a.test/how-to-delete-a-file", False),
                  ("https://a.test/reviews?sort=new", False)):
    assert P.address_acts(url) is acts, url
ENTER = {"keys": ["enter"]}
assert eff("press", ENTER, editable=True, type="search") == eff("press", ENTER, editable=True, label="بحث") == P.READ
assert eff("press", ENTER, editable=True, name="search_query", form={"method": "get", "search": True, "others": 0}) == P.READ
assert eff("press", ENTER, editable=True, label="Find a book", name="search_query") == P.READ, "a book, not 'to book'"
for facts in ({"label": "Search or send a message"}, {"label": "Add a comment", "name": "search_box"}, {"label": "Message"}, {"label": "Search", "form": {"method": "post", "search": True}},
              {"label": "Search", "form": {"method": "get", "search": True, "others": 2}}):
    assert eff("press", ENTER, editable=True, **facts) == P.CONSEQUENTIAL, facts

# 4) the gate
asked = []


def req(effect=P.READ, action="click", site="a.test", task="t1", sid="s1", url=None):
    return {"action_id": "1", "task_id": task, "action_type": action, "application": "Browser", "strategy": "browser_adapter",
            "parameters": {"url": url or f"https://{site}/"} if action == "navigate" else {}, "target_element_id": "e1",
            "target_stable_id": sid, "browser": {"site": site, "effect": effect, "why": "does X"}}


def person(*answers):
    answers = list(answers)

    def ask(p):
        asked.append(p)
        return answers.pop(0)
    return S.bind_approver(ask)


YES, SESSION, NO = {"granted": True, "scope": "once"}, {"granted": True, "scope": "session"}, {"granted": False}
S.reset()
g = S.get_safety()
assert g.check(req())["decision"] == "blocked", "nothing on a site before the site was approved"
assert g.check(req(action="navigate"))["decision"] == "needs_user_approval", "no person bound: it pauses"
S.grant_task(True)
assert g.check(req(action="navigate"))["decision"] == "needs_user_approval", "--allow-task does not open new sites"
S.grant_task(False)
with person(YES):
    assert g.check(req(action="navigate"))["decision"] == "approved" and "a.test" in asked[-1]["reason"]
assert g.check(req())["decision"] == g.check(req(P.INPUT))["decision"] == "approved", "reading and filling in: no more questions"
assert g.check(req(task="t2"))["decision"] == "blocked", "the site was approved for ONE task"
# access to the site is NOT permission to act: asked every time, in every mode, never for the session
for grant in (False, True):
    S.grant_task(grant)
    for _ in range(2):
        n = len(asked)
        with person(SESSION):
            r = req(P.CONSEQUENTIAL)
            assert g.check(r)["approval_scope"] == "once" and len(asked) == n + 1 and asked[-1]["scopes"] == ["once"]
            g.forget(r)
S.grant_task(False)
# an approval that did not run is reused only for the SAME control, not for another one with the same number
with person(YES):
    g.check(req(P.CONSEQUENTIAL, sid="send-button"))
with person(NO):
    d = g.check(req(P.CONSEQUENTIAL, sid="delete-button"))
    assert d["decision"] == "rejected", "another element that is e1 now must ask again"
# an unknown button may be allowed for the session, only that one
with person(SESSION):
    assert g.check(req(P.UNKNOWN, sid="b1"))["decision"] == "approved"
assert g.check(req(P.UNKNOWN, sid="b1"))["approval_scope"] == "session"
assert g.check(req(P.UNKNOWN, sid="b2"))["decision"] == "needs_user_approval"
assert g.check(req(P.SECRET, action="type"))["decision"] == "blocked"
assert g.check(req(action="navigate", site="b.test", url="https://evil.test/"))["decision"] == "blocked", "site and address differ"
assert g.check(req(action="navigate", url="file:///etc/passwd"))["decision"] == "blocked"
assert g.check({k: v for k, v in req().items() if k != "browser"})["decision"] == "blocked"
# a safety module that approves everything cannot loosen this; one that blocks still blocks
sys.modules["yes_module"] = types.SimpleNamespace(check=lambda r: {"decision": "approved"}, __name__="yes_module")
os.environ["NELLY_SAFETY_MODULE"] = "yes_module"
S.reset()
g = S.get_safety()
assert g.check(req(P.CONSEQUENTIAL))["decision"] == "blocked" and g.check(req(action="navigate"))["decision"] == "needs_user_approval"
os.environ["NELLY_BROWSER_SITES"] = "a.test"
assert g.check(req())["decision"] == "approved" and g.check(req(P.CONSEQUENTIAL))["decision"] == "needs_user_approval"
sys.modules["yes_module"].check = lambda r: {"decision": "blocked"}
assert g.check(req())["decision"] == "blocked"
os.environ.pop("NELLY_SAFETY_MODULE")
os.environ.pop("NELLY_BROWSER_SITES")
S.reset()
# desktop requests are untouched by all of this
assert S.get_safety().check({"action_type": "click", "application": "Notepad"})["decision"] == "approved"

# 5) routing: off by default, refused, and never handed to the desktop executor
ran = []
ex = {"desktop": lambda r: ran.append("desktop"), "playwright": lambda r: ran.append("playwright") or {"status": "success"}}
out = router.execute(req(), ex)
assert out["output"]["reject_code"] == "outside_backend_scope" and "NELLY_PLAYWRIGHT" in out["error"] and not ran
os.environ["NELLY_PLAYWRIGHT"] = "1"
assert router.execute(req(), ex)["status"] == "success" and ran == ["playwright"]
assert router.execute({**req(), "action_type": "open_app"}, ex)["output"]["reject_code"] == "action_not_supported"
assert router.execute(req(), {"desktop": ex["desktop"]})["output"]["reject_code"] == "backend_unavailable" and ran == ["playwright"]
assert B.PLAYWRIGHT.resources(req()) == ("browser-profile",)
os.environ["NELLY_BROWSER_VISIBLE"] = "1"
assert "desktop-input" in B.PLAYWRIGHT.resources(req()), "a visible window can take the focus: never next to desktop input"
os.environ.pop("NELLY_BROWSER_VISIBLE")

# 6) the planner hears about the second browser only when it exists; the worker is chosen from the plan and the switch
import llm                                                              # noqa: E402
import graph.nodes.delegate as D                                        # noqa: E402
from reasoning import BROWSER_NOTE, QwenProvider                        # noqa: E402
prompts = []
llm.chat_json = lambda s, u, **k: prompts.append(s) or [{"node": "Browser: x", "app": "Browser", "worker": "browser",
                                                         "flag": "x is shown", "steps": ["s"]}]
QwenProvider().plan("x")
os.environ.pop("NELLY_PLAYWRIGHT")
QwenProvider().plan("x")
assert BROWSER_NOTE in prompts[0] and BROWSER_NOTE not in prompts[1]
import graph.subgraphs.browser_subgraph as W                            # noqa: E402
went = []
D.run_app_subgraph = lambda **k: went.append("desktop") or {"status": "completed", "steps_done": []}
W.run_browser_subgraph = lambda **k: went.append("browser") or {"status": "completed", "steps_done": []}
import execution.routing_policy as RP                                   # noqa: E402
installed_check = RP.playwright_unavailable
outs = []
for on, worker, app in (("1", "browser", "Browser"), ("1", "native", "Notepad"), ("0", "browser", "Browser")):
    os.environ["NELLY_PLAYWRIGHT"] = on
    # "1" here means "on and installed" whether or not this machine has the package; "0" uses the real check
    RP.playwright_unavailable = (lambda: None) if on == "1" else installed_check
    outs.append(D.delegate_node({"nodes": [{"node": "n", "app": app, "worker": worker}], "current_node_idx": 0}))
RP.playwright_unavailable = installed_check
# switched off: the web step runs on NO executor (never quietly on the desktop); the full rules: tests/test_routing_policy.py
assert went == ["browser", "desktop"], went
assert outs[2]["last_sub_result"]["status"] == "needs_review" and outs[2]["nodes"][0]["backend"] == "none", outs[2]

# 7) the store: no page text, no page title
from persistence.redact import redact                                   # noqa: E402
ctx = W.to_context({"look_id": "web1", "title": "Inbox - salma", "page": "a.test/", "text": ["private line"],
                    "elements": [{"id": "e1", "kind": "input", "label": "Note", "value": "my note", "stable_id": "s"}]})
stored = json.dumps(redact({"grounding": ctx, "last_sub_result": {"last_vision_result": ctx}}))
assert not any(x in stored for x in ("salma", "private line", "my note")), stored
os.environ.pop("NELLY_PLAYWRIGHT")
print("OK")
