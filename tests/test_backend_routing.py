"""Router: the desktop executor stays the default, refusals are explicit, and no request reaches a second backend."""
import os
import sys
import threading
import time
import types
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1")
from execution import backends as B                                     # noqa: E402
from execution import router as R                                       # noqa: E402
from execution.resources import ResourceLocks                           # noqa: E402
from graph import control                                               # noqa: E402

control.reset()


def req(action="click", strategy="vision_fallback", app="Notepad", **params):
    return {"action_id": "a1", "task_id": "t1", "action_type": action, "application": app,
            "strategy": strategy, "parameters": params}


seen = []
answer = {"status": "success", "output": {}}


def desktop(r):
    seen.append(r)
    return answer


# 1) every desktop strategy, and a request without one, goes to the desktop executor; its answer is untouched
for s in ("vision_fallback", "desktop_adapter", "ui_automation", "keyboard_action", None):
    r = req(strategy=s)
    assert R.execute(r, {"desktop": desktop}) is answer and seen.pop() is r, s
# an action this executor does not know is still ITS answer to give, as before
R.execute(req("something_new"), {"desktop": desktop})
assert seen.pop()["action_type"] == "something_new"

# 2) a browser (or unknown) strategy is refused, never handed to the desktop executor
for s in ("browser_adapter", "telepathy", ""):
    out = R.execute(req(strategy=s), {"desktop": desktop})
    assert out["status"] == "blocked" and out["output"]["reject_code"] == "backend_unavailable" and not seen, out
    assert out["strategy_used"] == "none" and out["action_id"] == "a1" and out["verification_status"] == "not_verified"

# 3) a second backend (a fake one): explicit actions and scope; refusals and failures never move to the other backend
other_calls = []
OTHER = B.Backend(name="other", strategies=frozenset({"browser_adapter"}), resources=lambda r: ("page:1",),
                  actions=frozenset({"click"}),
                  scope=lambda r: None if r["application"] == "allowed" else "this target is not authorized")


def other(r):
    other_calls.append(r)
    return {"status": "failed", "output": {}, "error": "half done"}


def go(r, executors=None):
    return R.execute(r, executors or {"desktop": desktop, "other": other}, backends=(B.DESKTOP, OTHER))


for r, code in ((req("press", "browser_adapter", "allowed"), "action_not_supported"),
                (req("click", "browser_adapter", "elsewhere"), "outside_backend_scope")):
    out = go(r)
    assert out["status"] == "blocked" and out["output"]["reject_code"] == code and not other_calls and not seen, out
assert go(req("click", "browser_adapter", "allowed"))["error"] == "half done"
assert len(other_calls) == 1 and not seen, "a failed action must not be repeated or moved to the desktop"


def boom(r):
    other_calls.append(r)
    raise OSError("broke in the middle")


other_calls.clear()
try:
    go(req("click", "browser_adapter", "allowed"), {"desktop": desktop, "other": boom})
    raise AssertionError("the exception must reach the caller")
except OSError:
    assert len(other_calls) == 1 and not seen
assert R.LOCKS.held() == (), "locks are released after an exception"

# 4) locks: one name per app whatever it is called; open_app also takes the app it starts
assert B.DESKTOP.resources(req(app="Windows Calculator")) == ("desktop-input", "app:calculator")
assert B.DESKTOP.resources({**req("open_app"), "parameters": {"app": "calc"}}) == \
    ("desktop-input", "app:calculator", "app:notepad")
assert B.DESKTOP.resources({"action_type": "press"}) == ("desktop-input",)

# two desktop actions never overlap, even in different apps; a backend with other resources does overlap
active, most = [0], [0]


def slow(r):
    active[0] += 1
    most[0] = max(most[0], active[0])
    time.sleep(0.05)
    active[0] -= 1
    return answer


def threads(*fns):
    errs = []

    def safe(f):
        try:
            f()
        except BaseException as e:                                      # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=safe, args=(f,), daemon=True) for f in fns]
    [t.start() for t in ts]
    [t.join(15) for t in ts]
    assert not errs and not any(t.is_alive() for t in ts), errs


threads(*[lambda a=a: R.execute(req(app=a), {"desktop": slow}) for a in ("Notepad", "Paint", "Notepad", "Calculator")])
assert most[0] == 1, most
meet = threading.Barrier(2, timeout=5)
pair = {"desktop": lambda r: meet.wait(), "other": lambda r: meet.wait()}
threads(lambda: go(req(), pair), lambda: go(req("click", "browser_adapter", "allowed"), pair))

# 5) waiting ends with a clear result: busy after the timeout, cancelled on stop. The executor is never called
locks = ResourceLocks()
with locks.hold(["desktop-input"], timeout=1):
    def busy():
        out = R.execute(req(), {"desktop": desktop}, locks=locks, timeout=0.1)
        assert out["status"] == "blocked" and out["output"]["reject_code"] == "resource_busy", out

    def stopped():
        threading.Timer(0.1, control.cancel).start()
        out = R.execute(req(), {"desktop": desktop}, locks=locks, timeout=30)
        assert out["status"] == "cancelled", out
    threads(busy)
    threads(stopped)
assert not seen
# with a free lock the executor still answers the stop switch itself, as before
assert R.execute(req(), {"desktop": desktop}) is answer and seen.pop()
control.reset()

# 6) the worker goes through the router, with whatever executor it selected; a refusal stops the step
import graph.subgraphs.app_subgraph as A                                # noqa: E402
A.HAS_ADAPTER = True
held = []
A.desktop_adapter = types.SimpleNamespace(
    execute=lambda r: (held.append(R.LOCKS.held()), {"status": "success"})[1])
built = A._build_request({"action": "press", "params": {"keys": ["a"]}, "element": {}}, "Notepad", "t1")
assert A._act(built) == {"status": "success", "output": {"action_type": "press"}}
assert held == [("app:notepad", "desktop-input")], held
out = A._act({**built, "strategy": "browser_adapter"})
assert out["status"] == "blocked" and out["output"]["action_type"] == "press" and len(held) == 1, out
print("OK")
