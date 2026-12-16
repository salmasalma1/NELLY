"""Verify never turns a failure into a success: 'X is gone' flags, "false" as text, a user's no, repeated names."""
import os
import sys
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1")
os.environ.pop("NELLY_VERIFIER", None)
import llm                                                              # noqa: E402
import verifier as V                                                    # noqa: E402
from graph.nodes.plan_check import check_plan                           # noqa: E402
from graph.nodes.verify import finalize_node, verify_step_node          # noqa: E402

DONE = {"status": "completed", "steps_done": [{"status": "success", "execution": {"action_type": "press"}}]}


def look(*texts):
    return {"screenshot_id": "s", "window_title": "Documents",
            "elements": [{"id": f"e{i}", "type": "text", "text": t} for i, t in enumerate(texts)]}


# 1) the delete did not work: the file is still on screen, so the name being found is NOT proof
gone = {"flag": "the file 'notes.txt' is no longer in the Documents folder", "steps": ["x"]}
v = V.ScreenVerifier(use_model=False).verify(gone, DONE, look("notes.txt"))
assert not v["passed"] and v["evidence"] == {"still_there": ["notes.txt"]}, v
llm.available = lambda: True
asked = []
llm.chat_json = lambda s, u, **k: asked.append(u) or {"passed": True, "confidence": .9, "reason": "not listed"}
assert V.ScreenVerifier().verify(gone, DONE, look("other.txt"))["passed"] and asked
# ordinary flags keep the free check; negative words inside quoted text or a file name do not count
asked.clear()
for flag, text in (("Notepad shows 'do not forget'", "do not forget"), ("not.txt is listed in Documents", "not.txt")):
    assert not V.absent_flag(flag)
    assert V.ScreenVerifier().verify({"flag": flag, "steps": []}, DONE, look(text))["passed"] and not asked, flag

# 2) "false" as a string is false
llm.chat_json = lambda s, u, **k: {"passed": "false", "confidence": .9, "ok": "false"}
assert not V.ScreenVerifier()._ask_model("f", {}, {"elements": []})["passed"]
assert check_plan("g", [{"node": "A"}])["ok"] is False
assert V.is_true(True) and V.is_true("True") and not any(map(V.is_true, ("false", "no", None, 0, {})))

# 3) the user said no: stop, no re-plan, no question; the final status says so
node = {"id": "n1", "node": "Explorer: delete a", "app": "File Explorer", "flag": "a is gone", "status": "failed"}
out = verify_step_node({"nodes": [node], "current_node_idx": 1,
                        "last_sub_result": {"status": "failed", "denied_by_user": True, "error": "user said no"}})
assert out["status"] == "escalate" and out["denied"] and not out["requires_user"] and "replans" not in out, out
assert finalize_node({"nodes": [node], **out})["status"] == "denied"

# 4) two sub-goals with the same name are counted one by one
two = [{"id": "n1", "node": "Same"}, {"id": "n2", "node": "Same"}]
ok = {"node": "Same", "passed": True, "executed": True, "method": "x"}
assert finalize_node({"nodes": two, "verifications": [{**ok, "idx": 0}, {**ok, "idx": 1}]})["status"] == "completed"
assert finalize_node({"nodes": two, "verifications": [{**ok, "idx": 0}]})["status"] == "incomplete"
print("OK")
