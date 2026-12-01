import os as _o0; _o0.environ.setdefault("NELLY_DRY_RUN", "1")
"""The worker loop's extra actions: wait, ask_user, chained key presses ("then"), and the "screen changed" line.
Fakes only: no model, no screen, nothing is pressed."""
import os
import sys
import types
sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
os.environ.pop("NELLY_LIVE_INPUT", None)
os.environ["NELLY_FIND_RETRIES"] = "0"
import llm                                                          # noqa: E402
import graph.action_decider as D                                    # noqa: E402
import graph.subgraphs.app_subgraph as A                           # noqa: E402

BOX = {"id": "e1", "type": "input", "text": "Message", "bbox_norm": [.1, .8, .9, .9], "confidence": .9,
       "clickable": True, "source": "fast"}
CTX = {"app": "Notepad", "elements": [BOX], "all_elements": [BOX], "needs_review": False, "vision_source": "t",
       "warnings": [], "quality": {"score": .9, "reasons": []}, "status": "ok", "window_title": "w"}
A.perceive_screen = lambda app, target, screenshot=None, scenario=None: CTX
calls, prompts = [], []


def execute(req):
    calls.append((req["action_type"], tuple((req.get("parameters") or {}).get("keys") or ())))
    return {"action_id": req["action_id"], "task_id": req["task_id"], "status": "success",
            "verification_status": "not_verified", "strategy_used": "fake", "duration_ms": 0,
            "output": {"dry_run": False}, "error": None, "screenshot_after_ref": None}


A.desktop_adapter = types.SimpleNamespace(execute=execute, live_requested=lambda: False)
A.HAS_ADAPTER = True
llm.available = lambda: True


def run(answers, max_actions=3):
    calls.clear(); prompts.clear()
    seq = list(answers)

    def fake(system, user, **k):
        prompts.append(user)
        return seq.pop(0) if len(seq) > 1 else seq[0]
    llm.chat_json = fake
    return A.run_app_subgraph("Notepad", "write hello", ["type hello"], "t", flag="x", max_actions=max_actions)


finish = {"action": "finish", "why": "done"}

# 1) chain: type, then enter -> two executor calls, in order, both through Safety
r = run([{"action": "type", "element_id": "e1", "text": "hello", "then": [{"action": "press", "keys": ["enter"]}],
          "why": "write"}, finish])
assert calls == [("type", ()), ("press", ("enter",))], calls
assert r["status"] == "completed" and "then pressed enter" in prompts[-1], (r, prompts[-1])

# a banned follow-up and anything that is not a press are dropped, the main action still runs
out = D._from_model({"action": "type", "element_id": "e1", "text": "x",
                     "then": [{"action": "press", "keys": ["win", "r"]}, {"action": "click", "element_id": "e1"},
                              {"action": "press", "keys": ["enter"]}, {"action": "press", "keys": ["tab"]},
                              {"action": "press", "keys": ["tab"]}]}, CTX, loop=True)
assert out["then"] == [{"keys": ["enter"]}, {"keys": ["tab"]}] and "then ignored" in out["why"], out
assert "then" not in D._from_model({"action": "type", "element_id": "e1", "text": "x",
                                    "then": [{"action": "press", "keys": ["enter"]}]}, CTX)   # one-shot path: no chains

# 2) wait: no executor call, uses one action, bounded to 1..10 s
A._wait = lambda s: True
r = run([{"action": "wait", "seconds": 99, "why": "loading"}, finish])
assert calls == [] and r["status"] == "completed" and r["waits"] == [10], r
assert D._from_model({"action": "wait"}, CTX)["status"] == "unresolved"                      # loop only
A._wait = lambda s: False                                                                        # Ctrl+C while waiting
r = run([{"action": "wait", "seconds": 2, "why": "loading"}])
assert r["status"] == "cancelled", r

# 3) ask_user: stops with the planner's question marker, so the gateway shows it as is and resumes with the answer
r = run([{"action": "ask_user", "question": "Which Ahmed: Ahmed Ali or Ahmed Samir?", "why": "two match"}])
assert r["status"] == "needs_input" and r["error"] == "need your input: Which Ahmed: Ahmed Ali or Ahmed Samir?", r
assert calls == []
from graph import node_status as ns                                  # noqa: E402
assert ns.worker_to_node_status(r) == ns.NEEDS_INPUT
from gateway.report import final_report                              # noqa: E402
rep = final_report({"status": "escalated", "language": "en", "escalation": {"reason": r["error"]}, "nodes": []})
assert rep["question"] == "Which Ahmed: Ahmed Ali or Ahmed Samir?", rep
assert D._from_model({"action": "ask_user"}, CTX, loop=True)["status"] == "unresolved"       # needs a question

# 4) screen changed: first look, then the same screen after an action -> "no"
r = run([{"action": "press", "keys": ["ctrl", "end"], "why": "go"}, finish])
assert "Screen changed since the last action: no action yet" in prompts[0], prompts[0]
assert "Screen changed since the last action: no (" in prompts[1], prompts[1]
a = frozenset({("t", str(i)) for i in range(100)})
assert A.screen_change(a, a | {("t", "x")}).startswith("no")
assert A.screen_change(a, frozenset({("t", str(i)) for i in range(10, 110)})) == "a little"
assert A.screen_change(a, frozenset({("u", "1")})) == "yes"
print("ok")
