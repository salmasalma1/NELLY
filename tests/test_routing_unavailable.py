"""The agreed routing policy, end to end with fakes only (no browser, no model, no real input):
  Windows app -> desktop; web work -> Playwright; Playwright unavailable or failing -> an explicit failure, never a silent
  move to the desktop; a desktop fallback only on an explicit "allow" from the safety policy; the router's choice is
  final, the executor that runs matches it, and the decision is observable without the user's words."""
import contextlib
import io
import json
import os
import sys
import types
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1", NELLY_PLAYWRIGHT="1", NELLY_PLAN_CHECK="off")
for k in ("NELLY_LIVE_INPUT", "NELLY_SAFETY_MODULE", "NELLY_VERIFIER"):
    os.environ.pop(k, None)

from execution import backends as B                                     # noqa: E402
from execution import router                                            # noqa: E402
from execution import routing_policy as R                               # noqa: E402
from graph import control, safety_port                                  # noqa: E402
import graph.nodes.delegate as D                                        # noqa: E402
import graph.subgraphs.browser_subgraph as W                            # noqa: E402

control.reset()
REAL_BROWSER_WORKER = W.run_browser_subgraph          # the real browser worker, before any fake
REAL_CHECK, REAL_INSTALLED = R.playwright_unavailable, B.playwright_installed
SECRET_GOAL = "search amazon.com for a laptop, my password is hunter2 and my card is 4111111111111111"
USER_WORDS = ("amazon", "laptop", "hunter2", "4111111111111111", "password")


def step(text="Browser: find it", worker="browser", app="Browser", **kw):
    return {"id": "n1", "node": text, "worker": worker, "app": app, "flag": "it is shown", "steps": ["do it"], **kw}


def playwright(available: bool):
    """Available = switched on and installed (faked: this machine need not have it). Unavailable = the real check."""
    os.environ["NELLY_PLAYWRIGHT"] = "1" if available else "0"
    R.playwright_unavailable = (lambda: None) if available else REAL_CHECK


def gate_with(fallback=None):
    """A safety policy object: `fallback` is its authorize_backend_fallback, or None for a policy that has none."""
    class Policy:
        name = "test-policy"

        def check(self, request):
            return {"decision": "approved", "reason": "test"}
    p = Policy()
    if fallback is not None:
        p.authorize_backend_fallback = fallback
    safety_port._gate[0] = safety_port.Gate(p)


def mock_gate():
    safety_port.reset()                         # the next get_safety() builds the default gate: the mock


calls = []


def worker(name, result):
    return lambda **k: calls.append((name, k)) or {"app": k["app"], "node": k["node"], "steps_done": [], **result}


def delegate(goal, node, desktop=None, browser=None, **state):
    calls.clear()
    D.run_app_subgraph = worker("desktop", desktop or {"status": "completed"})
    W.run_browser_subgraph = worker("browser", browser or {"status": "completed"})
    return D.delegate_node({"goal": goal, "nodes": [node], "current_node_idx": 0, **state})


mock_gate()

# 1) a Windows application task -> the desktop backend, whatever the planner labelled it, Playwright on or off
for available in (True, False):
    playwright(available)
    for worker_label in ("native", "browser"):
        r = R.choose("open Notepad and type hello", step("Notepad: type hello", worker_label, "Notepad"))
        assert r["backend"] == "desktop" and r["reason"] == "a Windows application", (available, worker_label, r)
    out = delegate("open Notepad and type hello", step("Notepad: type hello", "native", "Notepad"))
    assert [c[0] for c in calls] == ["desktop"] and out["nodes"][0]["backend"] == "desktop", calls

# 2) a website task with Playwright available -> the Playwright backend, and only the browser worker runs
playwright(True)
r = R.choose("search amazon.com for a laptop", step())
assert r["backend"] == "playwright" and r["app"] == "Browser" and "error_code" not in r, r
out = delegate("search amazon.com for a laptop", step())
assert [c[0] for c in calls] == ["browser"] and out["nodes"][0]["backend"] == "playwright", calls

# 3) a website task with Playwright unavailable -> an explicit failure: backend "none", a clear fix, no worker runs
playwright(False)                               # switched off
r = R.choose("search amazon.com for a laptop", step())
assert r["backend"] == "none" and r["error_code"] == "playwright_off" and "NELLY_PLAYWRIGHT=1" in r["reason"], r
assert r["fallback"]["authorized"] is False, r
os.environ["NELLY_PLAYWRIGHT"] = "1"            # switched on, but the package is missing (faked: whatever this machine has)
B.playwright_installed = lambda: False
r = R.choose("search amazon.com for a laptop", step())
assert r["backend"] == "none" and r["error_code"] == "playwright_not_installed", r
assert "pip install -r requirements-browser.txt" in r["reason"] and "playwright install chromium" in r["reason"], r
B.playwright_installed = lambda: True
assert REAL_CHECK() is None, "switched on and installed: available"
B.playwright_installed = REAL_INSTALLED
for available_check in (lambda: ("playwright_off", "x"), lambda: ("playwright_not_installed", "y")):
    R.playwright_unavailable = available_check
    out = delegate("search amazon.com for a laptop", step())
    sub = out["last_sub_result"]
    assert not calls, "no worker of any kind runs"
    assert sub["status"] == "needs_review" and sub["backend"] == "none" and sub["error"].startswith("not run: "), sub
    assert sub["reject_code"] in ("playwright_off", "playwright_not_installed") and not sub["actions"], sub
    assert out["nodes"][0]["backend"] == "none" and out["nodes"][0]["status"] != "succeeded", out["nodes"][0]

# 4) Playwright fails to START -> an explicit failure of the browser worker; the desktop is never involved
playwright(True)


class BrowserError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class BrowserStopped(Exception):
    pass


class Browser:
    def look(self):
        raise BrowserError("backend_unavailable", "the Playwright backend is on but cannot start")


fake = types.ModuleType("execution.playwright_backend")
fake.BrowserError, fake.BrowserStopped, fake.BROWSER = BrowserError, BrowserStopped, Browser()
import execution                                                        # noqa: E402
import execution.desktop_adapter as DA                                  # noqa: E402
import llm                                                              # noqa: E402
saved = (sys.modules.get("execution.playwright_backend"), getattr(execution, "playwright_backend", None),
         DA.live_requested, llm.available, D.run_app_subgraph, W.run_browser_subgraph)
desktop_ran = []
try:
    sys.modules["execution.playwright_backend"], execution.playwright_backend = fake, fake
    DA.live_requested = lambda: True            # only inside this fake browser worker: no real input exists here
    llm.available = lambda: True
    D.run_app_subgraph = lambda **k: desktop_ran.append(k) or {"status": "completed", "steps_done": []}
    W.run_browser_subgraph = REAL_BROWSER_WORKER        # the real browser worker, with the fake Playwright under it
    out = D.delegate_node({"goal": "search amazon.com for a laptop", "nodes": [step()], "current_node_idx": 0})
    sub = out["last_sub_result"]
    assert sub["status"] == "needs_review" and "backend_unavailable" in sub["error"] and sub["backend"] == "playwright", sub
    assert not desktop_ran, "a browser that cannot start never moves the step to the desktop"
finally:
    if saved[0] is None:
        sys.modules.pop("execution.playwright_backend", None)
    else:
        sys.modules["execution.playwright_backend"] = saved[0]
    if saved[1] is None:
        execution.__dict__.pop("playwright_backend", None)
    else:
        execution.playwright_backend = saved[1]
    DA.live_requested, llm.available, D.run_app_subgraph, W.run_browser_subgraph = saved[2:]

# 5) no silent fallback: a failing web step stays failed (delegate), and a failing Playwright action is never handed to
#    the desktop executor (router), whatever happened
playwright(True)
for status in ("failed", "needs_review", "needs_regrounding", "needs_approval", "needs_input", "cancelled"):
    out = delegate("search amazon.com for a laptop", step(), browser={"status": status, "error": "x"})
    assert [c[0] for c in calls] == ["browser"] and out["last_sub_result"]["status"] == status, (status, calls)
ran = []
web_request = {"action_id": "a1", "task_id": "t1", "action_type": "click", "application": "Browser",
               "strategy": "browser_adapter", "browser": {"site": "example.com"}, "parameters": {}}
for outcome in ({"status": "failed", "output": {}, "error": "half done"}, OSError("crashed in the middle")):
    def pw(req, outcome=outcome):
        ran.append("playwright")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    executors = {"desktop": lambda req: ran.append("desktop") or {"status": "success", "output": {}}, "playwright": pw}
    ran.clear()
    try:
        res = router.execute(dict(web_request), executors)
        assert res["status"] == "failed", res
    except OSError:
        pass
    assert ran == ["playwright"], ran
os.environ["NELLY_PLAYWRIGHT"] = "0"            # the router refuses web actions too while Playwright is off
ran.clear()
res = router.execute(dict(web_request), executors)
assert res["status"] == "blocked" and res["output"]["reject_code"] == "outside_backend_scope" and not ran, res
playwright(False)

# 6) a desktop fallback for web work only on an explicit "allow" from the safety policy
mock_gate()
assert R.choose("search amazon.com for a laptop", step())["backend"] == "none", "the mock never allows it"
seen = []
for answer, allowed in (({"decision": "allow", "reason": "approved demo machine", "policy_id": "team-policy-1"}, True),
                        ({"decision": "allow"}, False),                     # no reason: not explicit
                        ({"decision": "allow", "reason": "   "}, False),
                        ({"decision": "approved", "reason": "x"}, False),   # only the exact word counts
                        (True, False), ("allow", False), (None, False),
                        (RuntimeError("policy crashed"), False)):
    def policy(request, answer=answer):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer
    gate_with(policy)
    r = R.choose(SECRET_GOAL, step())
    if allowed:
        assert r["backend"] == "desktop" and r["fallback"] == {"authorized": True, "policy": "team-policy-1",
                                                                "reason": "approved demo machine"}, r
        assert r["error_code"] == "playwright_off" and "safety policy allowed it" in r["reason"], r
    else:
        assert r["backend"] == "none" and r["fallback"]["authorized"] is False, (answer, r)
gate_with(None)                                 # a real policy without the function: no
assert R.choose(SECRET_GOAL, step())["backend"] == "none"
module = types.ModuleType("team_safety")        # the same function on a NELLY_SAFETY_MODULE module is found too
module.check = lambda request: {"decision": "approved", "reason": "t"}
module.authorize_backend_fallback = lambda request: {"decision": "allow", "reason": "module rule"}
safety_port._gate[0] = safety_port.Gate(safety_port._ModuleSafety(module))
assert R.choose(SECRET_GOAL, step())["fallback"]["reason"] == "module rule"
assert seen and all(set(s) == {"kind", "from", "to", "why", "node_id", "application"} for s in seen), seen
assert not any(w in json.dumps(seen).lower() for w in USER_WORDS), "the policy is asked without the user's words"
# an allowed fallback runs on the desktop worker, and the answer is kept on the node
gate_with(lambda request: {"decision": "allow", "reason": "approved demo machine"})
out = delegate("search amazon.com for a laptop", step())
assert [c[0] for c in calls] == ["desktop"] and out["nodes"][0]["backend_fallback"]["authorized"] is True, out["nodes"][0]
# the user's own browser is desktop work by the first rule: no fallback is asked for or recorded
seen.clear()
gate_with(lambda request: seen.append(request) or {"decision": "allow", "reason": "x"})
r = R.choose("reply to Ahmed in the Gmail tab I have open", step())
assert r["backend"] == "desktop" and "fallback" not in r and not seen, r
mock_gate()

# 7) the planner only suggests: the router's classification decides, in both directions
playwright(True)
assert R.choose("search amazon.com for a laptop", step(worker="native", app="Chrome"))["backend"] == "playwright"
assert R.choose("open Notepad and type hello", step("Notepad: type", "browser", "Notepad"))["backend"] == "desktop"
assert R.choose("summarise this page", step(worker="browser"))["backend"] == "desktop"
for label in ("browser", "native"):
    out = delegate("search amazon.com for a laptop", step(worker=label, app="Chrome" if label == "native" else "Browser"))
    assert [c[0] for c in calls] == ["browser"], (label, calls)
playwright(False)                               # and the planner's label cannot turn a refusal into a desktop run
for label, app in (("browser", "Browser"), ("native", "Chrome"), ("native", "Browser")):
    out = delegate("search amazon.com for a laptop", step(worker=label, app=app))
    assert not calls and out["nodes"][0]["backend"] == "none", (label, app, calls)

# 8) the executor that runs is the one the router chose: per step (the worker) and per action (the executor)
playwright(True)
for goal, node, expected in (("open Notepad and type hello", step("Notepad: type", "native", "Notepad"), "desktop"),
                             ("search amazon.com for a laptop", step(), "playwright")):
    out = delegate(goal, node)
    assert [c[0] for c in calls] == [{"desktop": "desktop", "playwright": "browser"}[expected]], calls
    assert out["nodes"][0]["backend"] == expected
import graph.subgraphs.app_subgraph as A                                # noqa: E402
handed = []
real_router = A.router
try:
    A.router = types.SimpleNamespace(execute=lambda req, executors: handed.append(sorted(executors)) or
                                     {"status": "success", "output": {}, "strategy_used": "fake"})
    A._act({"action_id": "a1", "task_id": "t1", "action_type": "click", "application": "Notepad"})
finally:
    A.router = real_router
assert handed == [["desktop"]], "the desktop worker offers the router its desktop executor only"
for strategy, backend in (("vision_fallback", "desktop"), ("desktop_adapter", "desktop"), (None, "desktop"),
                          ("browser_adapter", "playwright")):
    ran.clear()
    req = {**web_request, "strategy": strategy}
    res = router.execute(req, {"desktop": lambda r: ran.append("desktop") or {"status": "success", "output": {},
                                                                             "strategy_used": "interim_pyautogui"},
                               "playwright": lambda r: ran.append("playwright") or {"status": "success", "output": {},
                                                                                   "strategy_used": "playwright"}})
    assert ran == [backend], (strategy, ran)
    assert res["strategy_used"] == {"desktop": "interim_pyautogui", "playwright": "playwright"}[backend], res

# 9) a verification failure is never reported as success; neither is a step that no backend could run
from graph.nodes.verify import finalize_node, verify_step_node         # noqa: E402
import verifier                                                         # noqa: E402
real_get = verifier.get_verifier
try:
    verifier.get_verifier = lambda: types.SimpleNamespace(verify=lambda *a: {"passed": False, "reason": "flag not seen",
                                                                             "confidence": 0.9, "method": "fake"})
    out = delegate("search amazon.com for a laptop", step())
    state = {"goal": "g", "nodes": out["nodes"], "current_node_idx": 1, "last_sub_result": out["last_sub_result"],
             "max_replans": 0}
    v = verify_step_node(state)
    assert v["status"] == "escalate" and v["nodes"][0]["status"] == "failed", v
    final = finalize_node({**state, **v})
    assert final["status"] != "completed" and final["verification_summary"]["failed"] == 1, final
finally:
    verifier.get_verifier = real_get
playwright(False)
out = delegate("search amazon.com for a laptop", step())
state = {"goal": "g", "nodes": out["nodes"], "current_node_idx": 1, "last_sub_result": out["last_sub_result"]}
v = verify_step_node(state)
assert v["status"] == "escalate" and "not run:" in v["escalation_reason"], v
assert finalize_node({**state, **v})["status"] == "escalated"

# 10) the decision and the failure reason are observable (print, node, trace) without secrets or the user's words
from gateway.trace import build_trace                                   # noqa: E402
gate_with(lambda request: {"decision": "allow", "reason": "approved demo machine"})
for available, fallback in ((True, False), (False, False), (False, True)):
    playwright(available)
    if fallback:
        gate_with(lambda request: {"decision": "allow", "reason": "approved demo machine"})
    else:
        mock_gate()
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        out = delegate(SECRET_GOAL, step("Browser: find the price", worker="native", app="Chrome"))
    node = out["nodes"][0]
    view = build_trace({"goal": "(not part of routing)", "nodes": [node]})["nodes"][0]
    routing = {k: view[k] for k in ("backend", "backend_reason", "backend_fallback")}
    assert routing["backend"] and routing["backend_reason"], routing
    if not available:
        assert routing["backend_fallback"] and "[route]" in printed.getvalue(), (routing, printed.getvalue())
    blob = (json.dumps(routing) + printed.getvalue() + json.dumps(out["last_sub_result"].get("error") or "")).lower()
    assert not any(w in blob for w in USER_WORDS), blob
mock_gate()
playwright(True)
R.playwright_unavailable = REAL_CHECK
os.environ.pop("NELLY_PLAYWRIGHT", None)
print("OK")
