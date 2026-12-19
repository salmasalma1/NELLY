"""Router backend guard: inside a plan step's route_scope only the selected backend receives requests, and the log of
what ran (backend + executor function) comes from the router itself. Also: the Playwright backend records its start-up
events (launched / failed, always NELLY's own profile). No browser, no screen, no real input."""
import asyncio
import os
import sys
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1")
os.environ.pop("NELLY_LIVE_INPUT", None)
from execution import playwright_backend as P                           # noqa: E402
from execution import router as R                                       # noqa: E402
from graph import control                                               # noqa: E402

control.reset()


def req(action="click", strategy="vision_fallback", aid="a1"):
    return {"action_id": aid, "task_id": "t1", "action_type": action, "application": "Notepad",
            "strategy": strategy, "parameters": {}}


sent = []


def desktop(r):
    sent.append(("desktop", r["action_id"]))
    return {"status": "success", "output": {}}


def playwright(r):
    sent.append(("playwright", r["action_id"]))
    return {"status": "failed", "output": {}}


both = {"desktop": desktop, "playwright": playwright}

# 1) outside a scope nothing changes: the request goes to its backend and the executor's answer is returned as it is
assert R.execute(req(), both)["status"] == "success" and sent.pop() == ("desktop", "a1")

# 2) a step routed to Playwright: a desktop request is refused BEFORE it is sent, and the refusal is logged
with R.route_scope("playwright") as scope:
    out = R.execute(req(aid="d1"), both)
assert sent == [], sent
assert out["status"] == "blocked" and out["strategy_used"] == "none"
assert out["output"]["reject_code"] == "backend_mismatch", out
assert scope["dispatches"] == []
assert scope["refusals"] == [{"action_id": "d1", "action_type": "click", "backend": "desktop",
                              "reject_code": "backend_mismatch"}], scope["refusals"]

# 3) a step routed to the desktop: a browser request is refused the same way
with R.route_scope("desktop") as scope:
    out = R.execute(req("navigate", "browser_adapter", aid="b1"), both)
assert sent == [] and out["output"]["reject_code"] == "backend_mismatch", out
assert scope["refusals"][0]["backend"] == "playwright"

# 4) the selected backend runs, and the log names the executor function that really ran and its status
with R.route_scope("desktop") as scope:
    R.execute(req(aid="d2"), both)
    R.execute(req("type", "keyboard_action", aid="d3"), both)
assert sent == [("desktop", "d2"), ("desktop", "d3")], sent
sent.clear()
assert [d["action_id"] for d in scope["dispatches"]] == ["d2", "d3"]
d = scope["dispatches"][0]
assert (d["backend"], d["executor_name"], d["status"]) == ("desktop", __name__, "success"), d
assert d["executor_function"] == f"{__name__}.desktop", d
os.environ["NELLY_PLAYWRIGHT"] = "1"                           # the router's own scope check needs it; nothing starts
with R.route_scope("playwright") as scope:
    R.execute({**req("navigate", "browser_adapter", aid="p1"), "browser": {"site": "example.com"}}, both)
os.environ.pop("NELLY_PLAYWRIGHT")
assert sent.pop() == ("playwright", "p1")
assert scope["dispatches"][0]["status"] == "failed"          # the executor's own status, not "it was sent"

# 5) an executor that raises: logged as "exception", and the exception still reaches the caller
def boom(r):
    raise RuntimeError("x")


with R.route_scope("desktop") as scope:
    try:
        R.execute(req(aid="e1"), {"desktop": boom})
        raise AssertionError("the exception was swallowed")
    except RuntimeError:
        pass
assert scope["dispatches"][0]["status"] == "exception"

# 6) a bound method (the Playwright executor) is named by its class
name, function = R.executor_identity(P.BROWSER.execute)
assert (name, function) == ("playwright_backend", "execution.playwright_backend._Browser.execute"), (name, function)

# 7) scopes do not leak: after the block, and in a nested block, the right backend is in force
with R.route_scope("playwright"):
    with R.route_scope("desktop") as inner:
        R.execute(req(aid="n1"), both)
    assert inner["dispatches"][0]["backend"] == "desktop"
    assert R.execute(req(aid="n2"), both)["output"]["reject_code"] == "backend_mismatch"
assert R.execute(req(aid="n3"), both)["status"] == "success"
assert sent == [("desktop", "n1"), ("desktop", "n3")], sent

# 8) Playwright start-up events: a failed launch is recorded with NELLY's own profile, a fake launch is recorded as
#    launched; nothing real starts
class FakeContext:
    pages = []

    def set_default_timeout(self, ms): pass
    def set_default_navigation_timeout(self, ms): pass
    async def route(self, pattern, handler): pass
    def on(self, event, handler): pass
    async def new_page(self): return None


class FakeChromium:
    def __init__(self, fail): self.fail = fail

    async def launch_persistent_context(self, folder, **options):
        if self.fail:
            raise RuntimeError("Executable doesn't exist at /nowhere")
        return FakeContext()


class FakePW:
    def __init__(self, fail): self.chromium = FakeChromium(fail)
    async def stop(self): pass


class FakeStarter:
    def __init__(self, fail): self.fail = fail
    async def start(self): return FakePW(self.fail)


import playwright.async_api as api                                       # noqa: E402  (installed in the venv)
real = api.async_playwright
try:
    for fail in (True, False):
        api.async_playwright = lambda fail=fail: FakeStarter(fail)
        b = P._Browser()
        try:
            asyncio.run(b._open())
            assert not fail, "a failed launch must raise"
        except P.BrowserError as e:
            assert fail and e.code == "backend_unavailable", e
        names = [e["event"] for e in b.events]
        if fail:
            assert names == ["playwright.started", "context.launch_failed"], names
            ev = b.events[-1]
            assert ev["error_type"] == "RuntimeError" and ev["profile"] == "nelly-own", ev
            assert ev["profile_dir"] == P.profile_dir()
        else:
            assert names == ["playwright.started", "context.launched"], names
            asyncio.run(b._open())
            assert b.events[-1]["event"] == "context.reused"
        assert all("time" in e for e in b.events)
finally:
    api.async_playwright = real

print("OK router backend guard")
