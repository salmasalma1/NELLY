import os as _o0; _o0.environ.setdefault("NELLY_DRY_RUN", "1")  # tests never move the real mouse
import sys, os, types
sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
from graph import safety_port as sp

def req(action="click", app="Notepad", **k):
    return {"action_id": "a1", "task_id": "t", "action_type": action, "application": app,
            "risk_level": sp.classify(action)[0], "reversible": True, "parameters": {}, **k}

# 1) vocabulary = the safety module's frozen schema; legacy spellings are mapped and flagged; unknown fails closed
assert sp.normalize_decision({"decision": "denied"})["decision"] == "rejected"
d = sp.normalize_decision({"decision": "needs_approval"}); assert d["decision"] == "needs_user_approval" and d["normalized_from"] == "needs_approval"
assert sp.normalize_decision({"decision": "allow"})["decision"] == "approved"
assert sp.normalize_decision({"decision": "banana"})["decision"] == "blocked"
assert sp.normalize_decision(None)["decision"] == "blocked"
assert sp.normalize_decision({})["decision"] == "blocked"

# 2) mock policy: low risk approved; always-ask asks; outside allowlist asks; strict asks above low
sp.reset(); g = sp.get_safety()
r = g.check(req("click")); assert r["decision"] == "approved" and r["mock"] and r["policy_mode"] == "standard" and r["proposal_hash"]
assert g.check(req("delete_file"))["decision"] == "needs_user_approval"
assert g.check(req("click", app="SomeUnknownApp"))["decision"] == "needs_user_approval"
assert g.check(req("open_app", app="Discord"))["decision"] == "approved"                 # in the app catalog
assert g.check(req("click", app="Calculator"))["decision"] == "approved"
assert g.check(req("open_app", app="PowerShell"))["decision"] == "needs_user_approval"   # forbidden: never in the catalog
assert g.check(req("open_app", app="regedit"))["decision"] == "needs_user_approval"
os.environ["NELLY_APP_ALLOWLIST"] = "Notepad"                                             # the variable lists the apps exactly
assert sp.get_safety().check(req("click", app="Discord"))["decision"] == "needs_user_approval"
assert sp.get_safety().check(req("click", app="Notepad"))["decision"] == "approved"; del os.environ["NELLY_APP_ALLOWLIST"]
os.environ["NELLY_POLICY_MODE"] = "strict"; sp.reset()
assert sp.get_safety().check(req("type"))["decision"] == "needs_user_approval"
assert sp.get_safety().check(req("click"))["decision"] == "approved"
del os.environ["NELLY_POLICY_MODE"]

# 3) no approver bound -> pauses, and the reason says so (never a silent yes)
sp.reset(); g = sp.get_safety(); r = g.check(req("send_message"))
assert r["decision"] == "needs_user_approval" and r["approver"] == "none" and "no approver bound" in r["reason"]

# 4) bound approver: once, deny, session scope; always-ask collapses scope to once and never gets a session grant
asked = []
def approver(answer):
    def f(p): asked.append(p); return answer
    return f
os.environ["NELLY_POLICY_MODE"] = "strict"; sp.reset(); g = sp.get_safety()
with sp.bind_approver(approver({"granted": True, "scope": "session"})):
    r = g.check(req("type"))
    assert r["decision"] == "approved" and r["approval_scope"] == "session" and r["approval_id"] and asked[-1]["scopes"] == ["once", "session"]
    n = len(asked); r2 = g.check(req("type"))                                # same action+app later: no new question
    assert r2["decision"] == "approved" and r2["approval_scope"] == "session" and len(asked) == n
    r3 = g.check(req("delete_file")); assert asked[-1]["scopes"] == ["once"]    # no session option is offered
    assert r3["approval_scope"] == "once"
    r4 = g.check(req("click", app="SomeUnknownApp")); assert asked[-1]["scopes"] == ["once"]   # outside the allowlist: always asks
    n = len(asked); g.check(req("delete_file")); assert len(asked) == n           # approved earlier, attempt never ran: no identical second question
    g.forget(req("delete_file"))                                                  # it ran now: the 'once' approval is spent
    n = len(asked); g.check(req("delete_file")); assert len(asked) == n + 1       # the next identical action asks again
del os.environ["NELLY_POLICY_MODE"]
with sp.bind_approver(approver({"granted": False})):
    sp.reset(); r = sp.get_safety().check(req("send_message")); assert r["decision"] == "rejected" and r["approval_id"]
assert sp._approver[0] is None                                                    # unbound after the run

# 5) the proposal hash follows the request: a changed request has a different hash
a = req("click"); h = sp.proposal_hash(a); a["parameters"] = {"text": "x"}; assert sp.proposal_hash(a) != h

# 6) the safety module: used, normalized, and a crash fails closed
mod = types.ModuleType("fake_safety"); mod.check = lambda r: {"decision": "allow", "policy_id": "p1"}; sys.modules["fake_safety"] = mod
os.environ["NELLY_SAFETY_MODULE"] = "fake_safety"; sp.reset(); r = sp.get_safety().check(req("click"))
assert r["decision"] == "approved" and r["mock"] is False and r["normalized_from"] == "allow" and r["policy_id"] == "p1"
mod.check = lambda r: 1 / 0; sp.reset(); r = sp.get_safety().check(req("click"))
assert r["decision"] == "blocked" and "ZeroDivisionError" in r["reason"]
assert sp.safety_status()["live_safe"] is False
del os.environ["NELLY_SAFETY_MODULE"]; sp.reset()

# 6b) Mock safety is usable for dry runs but can never approve live desktop execution.
os.environ["NELLY_DRY_RUN"] = "1"; os.environ["NELLY_LIVE_INPUT"] = "0"; sp.reset()
assert sp.safety_status()["mock"] is True and sp.safety_status()["live_safe"] is False
import execution.desktop_adapter as dry_executor
dry_result = dry_executor.execute({"action_id": "dry-probe", "task_id": "dry-probe",
                                  "action_type": "press", "parameters": {"keys": ["ctrl", "k"]}})
assert dry_result["status"] == "success" and dry_result["output"]["dry_run"] is True
# A Gate first resolved during dry-run must not bypass the Live startup guard when reused.
os.environ["NELLY_DRY_RUN"] = "0"; os.environ["NELLY_LIVE_INPUT"] = "1"; sp.reset()
try:
    sp.get_safety()
    raise AssertionError("mock safety unexpectedly allowed live startup")
except RuntimeError as exc:
    assert "NELLY_SAFETY_MODULE" in str(exc)
# Cached gate case: initialize it safely, then request Live without the compatibility opt-in.
os.environ["NELLY_DRY_RUN"] = "1"; sp.reset(); cached_mock = sp.get_safety()
os.environ["NELLY_DRY_RUN"] = "0"
try:
    sp.get_safety()
    raise AssertionError("cached Mock gate bypassed live startup validation")
except RuntimeError as exc:
    assert "no real Safety provider" in str(exc)
# The CLI workflow sets LIVE_INPUT=1 without setting DRY_RUN. That must be live
# to the safety gate, matching execution.executor_bridge.live_requested().
os.environ.pop("NELLY_DRY_RUN", None); os.environ["NELLY_LIVE_INPUT"] = "1"; sp.reset()
assert sp.live_input_requested() is True
try:
    sp.get_safety()
    raise AssertionError("unset DRY_RUN incorrectly let Mock safety initialize in live mode")
except RuntimeError as exc:
    assert "no real Safety provider" in str(exc)
os.environ["NELLY_DRY_RUN"] = "1"; os.environ["NELLY_LIVE_INPUT"] = "1"; sp.reset()
assert sp.live_input_requested() is False  # explicit dry-run still takes precedence
os.environ["NELLY_DRY_RUN"] = "0"; sp.reset()
sp.reset(); mock_gate = sp.Gate(sp.MockSafety())
assert mock_gate.check(req("click"))["decision"] == sp.BLOCKED
import graph.subgraphs.app_subgraph as safety_worker
old_target, old_act = safety_worker.check_target, safety_worker._act
ran = []
safety_worker.check_target = lambda *_a, **_k: (True, "")
safety_worker._act = lambda *_a, **_k: ran.append(True)
sub = {"steps_done": []}
ok, _ = safety_worker._perform({"action": "click", "params": {}, "element": {"id": "e"}},
                               "Notepad", "t", mock_gate, sub, {"quality": {"score": 1}}, "click")
assert not ok and not ran and sub["last_safety_decision"]["decision"] == sp.BLOCKED
safety_worker.check_target, safety_worker._act = old_target, old_act
os.environ.pop("NELLY_SAFETY_MODULE", None)
try:
    sp.get_safety()
    raise AssertionError("missing real safety provider unexpectedly initialized for live mode")
except RuntimeError as exc:
    assert "no real Safety provider" in str(exc)
os.environ["NELLY_DRY_RUN"] = "1"; os.environ["NELLY_LIVE_INPUT"] = "0"; sp.reset()
mod.check = lambda r: {"decision": "blocked", "mock": False}
os.environ["NELLY_SAFETY_MODULE"] = "fake_safety"; sp.reset()
assert sp.safety_status()["provider"] == "fake_safety" and sp.safety_status()["live_safe"] is True
del os.environ["NELLY_SAFETY_MODULE"]; sp.reset()

# 6c) restricted Mock Live is limited to a session-bound Notepad scope.
os.environ["NELLY_DRY_RUN"] = "0"; os.environ["NELLY_LIVE_INPUT"] = "1"
os.environ["NELLY_ALLOW_MOCK_LIVE"] = "1"
os.environ["NELLY_MOCK_LIVE_PROFILE"] = sp.MOCK_LIVE_PROFILE
sp.reset(); gate = sp.get_safety()
assert gate.backend.name == "mock" and sp.safety_status()["live_safe"] is False
assert sp.safety_status()["restricted_mock_live"] is True
open_request = req("open_app", "Notepad", parameters={"app": "Notepad"})
focus_request = req("focus_window", "Notepad")
assert gate.check(open_request)["decision"] == sp.APPROVED
assert gate.check(open_request)["mock"] is True
assert gate.check(focus_request)["decision"] == sp.BLOCKED
for denied in (
        req("open_app", "PowerShell", parameters={"app": "PowerShell"}),
        req("type", "Notepad", target_element_id="textbox", parameters={"text": "hello"}),
        req("press", "Notepad", parameters={"keys": ["enter"]}),
        req("click", "Notepad", target_element_id="e1"),
        req("save_file", "Notepad", parameters={"path": "x.txt"}),
        req("open_app", "Notepad", parameters={"app": "Notepad", "command": "arbitrary"}),
        req("open_app", "Notepad", parameters={"app": "Notepad"}, destructive="deletes a file"),
):
    assert gate.check(denied)["decision"] == sp.BLOCKED, denied

# Mock executor: open_app reaches the existing worker only after its Gate decision;
# a blocked type request cannot reach the executor.
old_target, old_act = safety_worker.check_target, safety_worker._act
ran = []
safety_worker.check_target = lambda *_a, **_k: (True, "")
safety_worker._act = lambda *_a, **_k: ran.append(True) or {"status": "success", "output": {}}
sub = {"steps_done": []}
ok, _ = safety_worker._perform({"action": "open_app", "params": {"app": "Notepad"}, "element": {},
                                 "decider": "test", "why": "explicit test"},
                               "Notepad", "t", gate, sub, {"quality": {"score": 1}}, "open Notepad")
assert ok and ran == [True] and sub["actions"][-1]["mock"] is True
sub = {"steps_done": []}
ok, _ = safety_worker._perform({"action": "type", "params": {"text": "test"},
                                 "element": {"id": "textbox"}, "decider": "test", "why": "explicit test"},
                               "Notepad", "t", gate, sub, {"quality": {"score": 1}}, "type test")
assert not ok and ran == [True] and sub["actions"][-1]["result_status"] == "not_run"
safety_worker.check_target, safety_worker._act = old_target, old_act
os.environ.pop("NELLY_ALLOW_MOCK_LIVE", None); os.environ.pop("NELLY_MOCK_LIVE_PROFILE", None)
os.environ["NELLY_DRY_RUN"] = "1"; os.environ["NELLY_LIVE_INPUT"] = "0"; sp.reset()

# 7) worker: action rows carry the decision/approval; a changed request is not executed
import graph.subgraphs.app_subgraph as w
real_worker_act = w._act
w._act = lambda r: {"action_id": r["action_id"], "task_id": r["task_id"], "status": "success", "duration_ms": 5, "screenshot_after_ref": "s.png", "output": {}}
dec = {"action": "type", "params": {"text": "hi"}, "element": {"element_id": "e1"}, "decider": "llm", "why": "w"}
ctx = {"quality": {"score": 1}}
sub = {"steps_done": []}; sp.reset()
ok, _ = w._perform(dec, "Notepad", "t", sp.get_safety(), sub, ctx, "type hi")
row = sub["actions"][0]
assert ok and row["decision"] == "approved" and row["result_status"] == "success" and row["proposal_hash"] and row["risk_level"] == "medium" and row["policy_mode"] == "standard"
# paused: not run
sub = {"steps_done": []}; dec2 = {**dec, "action": "send_message"}
ok, _ = w._perform(dec2, "Notepad", "t", sp.get_safety(), sub, ctx, "send")
assert not ok and sub["status"] == "needs_approval" and sub["actions"][0]["result_status"] == "not_run" and sub["proposed_action"]["action_type"] == "send_message"
# rejected by the user: failed, not executed
sub = {"steps_done": []}; sp.reset()
with sp.bind_approver(approver({"granted": False})):
    ok, _ = w._perform(dec2, "Notepad", "t", sp.get_safety(), sub, ctx, "send")
assert not ok and sub["status"] == "failed" and "rejected" in sub["error"] and sub["actions"][0]["result_status"] == "not_run"
# tampering between approval and action
class Tamper:
    def check(self, r): d = sp.get_safety().backend.check(r); d["proposal_hash"] = "0" * 64; return d
sub = {"steps_done": []}; ok, _ = w._perform(dec, "Notepad", "t", Tamper(), sub, ctx, "x")
assert not ok and "changed after it was approved" in sub["error"] and sub["actions"][0]["result_status"] == "not_run"
w._act = real_worker_act

# 8) delegate carries action rows into state with node id and round
import graph.nodes.delegate as dl
from graph import node_status as ns
delegate_args = []
dl.run_app_subgraph = lambda **k: delegate_args.append(k) or {"app": "X", "status": "completed", "steps_done": [], "actions": [{"action_id": "z"}]}
s = {"session_id": "session-test", "goal": "type a sentence", "task_id": "t", "nodes": ns.fresh([{"id": "n1", "node": "A", "app": "X", "flag": "f", "steps": []}]), "current_node_idx": 0, "plan_round": 2}
out = dl.delegate_node(s); assert out["actions"] == [{"action_id": "z", "node_id": "n1", "round": 2}]
assert delegate_args[0]["session_id"] == "session-test" and delegate_args[0]["task_goal"] == "type a sentence"
print("OK safety gate")
