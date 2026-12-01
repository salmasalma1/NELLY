"""Executor-path hardening (adapted from the vision and execution code): exact observation binding, call_id must match,
strict parameters, more protected programs, supported_actions(), and stale plan nodes are never dispatched.
Offline: fakes only; the vision package ToolCall checks run only when the vision package is installed."""
import os
import sys
import types
sys.path.insert(0, ".")
os.environ["NELLY_DRY_RUN"] = "1"
os.environ.pop("NELLY_LIVE_INPUT", None)

from execution import desktop_adapter, executor_bridge as B         # noqa: E402
from execution.desktop import apps                                 # noqa: E402

# 1) each executor says which actions it really implements
assert "click" in desktop_adapter.supported_actions() and "open_app" in desktop_adapter.supported_actions()
assert set(B.supported_actions()) == set(B.TOOLS)

# 2) shells and script hosts are protected (no click/type/press while they are in front)
for p in ("python.exe", "pythonw.exe", "wsl.exe", "bash.exe", "wt.exe", "powershell_ise.exe", "cmd.exe"):
    assert p in apps.PROTECTED_PROCESSES, p

# 3) a vision package result for a DIFFERENT call is never reported as success
req = {"action_id": "a1", "task_id": "t", "action_type": "click", "application": "Notepad"}
ok_other = types.SimpleNamespace(status="ok", call_id="zzz", error=None, tool="click_element", screen_point=None)
r = B.from_action_result(req, ok_other, 0.0, True)
assert r["status"] == "failed" and r["reject_code"] == "result_mismatch", r
ok_same = types.SimpleNamespace(status="ok", call_id="a1", error=None, tool="click_element", screen_point=(5, 6))
r = B.from_action_result(req, ok_same, 0.0, True)
assert r["status"] == "success" and r["evidence"]["call_id_matches"] is True, r

# 4) the observation must be exactly the one the request names, and must contain the target
obs = {"screenshot_id": "s1", "elements": [{"id": "e1"}]}
assert B._observation({**req, "observation": obs, "observation_id": "s1", "target_element_id": "e1"}) == (obs, None)
assert B._observation({**req, "observation": obs, "observation_id": "s2"})[1][0] == "observation_mismatch"
assert B._observation({**req, "observation": obs, "observation_id": "s1",
                       "target_element_id": "e9"})[1][0] == "no_target_element"
assert B._observation({**req})[1][0] == "observation_mismatch"            # no observation_id: refuse
from vision import vision_adapter                                        # noqa: E402
vision_adapter._last[0] = {"screenshot_id": "s7", "observation": obs}
assert B._observation({**req, "observation_id": "s1"})[1][0] == "observation_mismatch"   # not the last frame
assert B._observation({**req, "observation_id": "s7", "target_element_id": "e1"}) == (obs, None)
vision_adapter._last[0] = None

# 5) strict parameters (needs the vision package's ToolCall)
def _vision_installed():
    import importlib.util
    try:
        return bool(importlib.util.find_spec("contracts") and importlib.util.find_spec("nelly_vision"))
    except (ImportError, ValueError):
        return False
if _vision_installed():
    def code(r):
        try:
            B.to_tool_call(r)
        except ValueError as e:
            return e.args[0]
        return "ok"
    assert code({**req, "action_type": "type", "parameters": {"text": "a\x00b"}}) == "bad_request"
    assert code({**req, "action_type": "type", "parameters": {"text": 5}}) == "bad_request"
    assert code({**req, "action_type": "press", "parameters": {"keys": ["ctrl", "s"]}}) == "ok"
    assert code({**req, "action_type": "press", "parameters": {"keys": ["ctrl", "ctrl"]}}) == "bad_request"
    assert code({**req, "action_type": "press", "parameters": {"keys": ["a", "b", "c", "d", "e"]}}) == "bad_request"
    assert code({**req, "action_type": "open_app", "application": "", "parameters": {}}) == "bad_request"

# 6) a node replaced by a re-plan while it waits is never run; Verify escalates it
from graph import node_status as ns                                       # noqa: E402
from graph.nodes import delegate as D, verify as V                        # noqa: E402
called = []
D.run_app_subgraph = lambda **k: called.append(k)
V.audit.record = lambda _s: None
state = {"task_id": "t1", "plan_round": 2, "current_node_idx": 0, "sub_results": [], "actions": [],
         "nodes": [{"id": "old-1", "node": "old task", "status": ns.SUPERSEDED}]}
out = D.delegate_node(state)
assert called == [] and out["last_sub_result"]["status"] == "needs_review" and out["current_node_idx"] == 1, out
v = V.verify_step_node({**state, **out})
assert v["status"] == "escalate" and "superseded" in v["escalation_reason"], v
assert called == []
print("test_executor_hardening OK" + ("" if _vision_installed() else " (ToolCall checks skipped: the vision package not installed)"))
