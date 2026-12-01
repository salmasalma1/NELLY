"""Delegator WITHOUT the vision package (contracts, nelly_vision). Needs no vision package itself.

- the default executor (execution/desktop_adapter.py) works and never imports execution.desktop or the bridge;
- the bridge returns a clear failure, and NELLY_EXECUTOR=desktop stops with a clear message (no traceback);
- tests/test_executor_bridge.py reports SKIP, and tests/run_all.py counts SKIP apart from PASS and FAIL.
Dry run only: NELLY_LIVE_INPUT is removed, pyautogui is never loaded, nothing is clicked or typed.
"""
import importlib.util
import os
import subprocess
import sys

os.environ.pop("NELLY_LIVE_INPUT", None)
os.environ["NELLY_DRY_RUN"] = "1"
os.environ.pop("NELLY_EXECUTOR", None)
sys.path.insert(0, ".")
sys.modules["contracts"] = None          # any import of these now raises ImportError, as if not installed
sys.modules["nelly_vision"] = None

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCKER = os.path.join(HERE, "no_vision")
MSG = "NELLY_EXECUTOR=desktop needs the vision package (contracts, nelly_vision) installed"
desktop_loaded = lambda: sorted(m for m in sys.modules                                      # noqa: E731
                                if m in ("execution.desktop", "execution.executor_bridge")
                                or m.startswith("execution.desktop."))

# 1) default path: the worker imports and runs our interim executor, and execution.desktop* is never imported
import graph.subgraphs.app_subgraph as A                           # noqa: E402
from execution import desktop_adapter as X                         # noqa: E402
X._load_pyautogui = lambda: None                                   # belt and braces: no pyautogui at all
assert A.desktop_adapter is X, A.desktop_adapter
req = {"action_id": "a1", "task_id": "t1", "action_type": "press", "parameters": {"keys": ["ctrl", "s"]},
       "application": "Notepad", "target_element_id": None}
r = A._act(req)
assert r["status"] == "success" and r["output"]["dry_run"] is True and r["action_id"] == "a1", r
assert desktop_loaded() == [], desktop_loaded()

# 2) the bridge (if someone calls it anyway): clear failure, no traceback, still nothing from execution.desktop
from execution import executor_bridge as B                            # noqa: E402
assert B.available() is False
r = B.execute({**req, "action_id": "a2"})
assert r["status"] == "failed" and r["reject_code"] == "executor_unavailable" and r["error"] == MSG, r
assert r["action_id"] == "a2" and r["output"]["reject_code"] == "executor_unavailable", r
try:
    B.require()
    raise AssertionError("require() did not stop")
except B.DesktopExecutorUnavailable as e:
    assert str(e) == MSG, e
assert desktop_loaded() == ["execution.executor_bridge"], desktop_loaded()   # the bridge only, never execution.desktop.*

# 3) in a fresh process with the vision package blocked (tests/no_vision): the switch stops with the message, the default works
env = {k: v for k, v in os.environ.items() if k not in ("NELLY_LIVE_INPUT", "NELLY_EXECUTOR")}
env["PYTHONPATH"] = os.pathsep.join(p for p in (BLOCKER, env.get("PYTHONPATH")) if p)
def py(code, **extra):
    # Some managed Python environments preload a global sitecustomize before PYTHONPATH is applied.
    # Load this test-only blocker explicitly so the test is deterministic in both environments.
    blocker_file = os.path.join(BLOCKER, "sitecustomize.py")
    bootstrap = f"import runpy; runpy.run_path({blocker_file!r})\n"
    return subprocess.run([sys.executable, "-c", bootstrap + code], env={**env, **extra},
                          capture_output=True, text=True)
p = py("import contracts")
assert p.returncode != 0 and "blocked by tests/no_vision" in p.stderr, p.stderr
p = py("import graph.subgraphs.app_subgraph", NELLY_EXECUTOR="desktop")
assert p.returncode == 1 and p.stderr.strip() == MSG, (p.returncode, p.stderr)
assert "Traceback" not in p.stderr, p.stderr
p = py("import sys, graph.subgraphs.app_subgraph as a; "
       "print(a.desktop_adapter.__name__, [m for m in sys.modules if m.startswith('execution.desktop.') "
       "or m in ('execution.desktop', 'execution.executor_bridge')])")
assert p.returncode == 0 and p.stdout.strip() == "execution.desktop_adapter []", p.stdout + p.stderr

# 4) the bridge test reports SKIP (exit 0) when the vision package is not installed
p = subprocess.run([sys.executable, os.path.join(HERE, "test_executor_bridge.py")], env=env, capture_output=True, text=True)
last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
assert p.returncode == 0 and last == "SKIP test_executor_bridge.py: the vision package (contracts) is not installed", \
    (p.returncode, p.stdout, p.stderr)

# 5) run_all counts SKIP as its own outcome
spec = importlib.util.spec_from_file_location("run_all", os.path.join(HERE, "run_all.py"))
RA = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RA)                                         # main() runs only as a script
assert RA.classify(0, "x\nSKIP test_x.py: reason\n") == "skip"
assert RA.classify(0, "test_x OK") == "pass"
assert RA.classify(0, "ok") == "pass" and RA.classify(0, "ok parse_json") == "pass"
assert RA.classify(1, "SKIP test_x.py: reason") == "fail"           # a SKIP line with a non-zero exit is a failure
assert RA.classify(0, "") == "fail" and RA.classify(0, "done") == "fail"

print("test_vision_missing OK")
