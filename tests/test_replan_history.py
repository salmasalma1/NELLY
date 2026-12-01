"""Re-plan history: each failed round is scored (0..1) and summarised without screen text; the re-plan prompt shows
the best two attempts plus the most recent one, de-duplicated, best LAST. Fake planner only."""
import sys
sys.path.insert(0, ".")
import llm                                                         # noqa: E402
import reasoning as R                                              # noqa: E402
from graph.nodes import director as D                              # noqa: E402

# 1) scoring and summary
nodes = [{"node": "Notepad: open it", "status": "verified"}, {"node": "Notepad: save as a.txt", "status": "failed"}]
res = {"actions": [{"action_type": "press", "result_status": "success"}, {"action_type": "click",
                                                                          "result_status": "failed"}]}
assert R.score_attempt(nodes, res) == round((1 + 0.3) / 2, 2)          # 0.65
assert R.score_attempt(nodes, {"actions": []}) == 0.5
assert R.score_attempt([{"node": "x", "status": "failed"}], None) == 0.0
assert R.score_attempt([{"node": "x", "status": "verified"}], None) == 0.95   # a failed round never scores 1
assert R.score_attempt(["junk"], "junk") == 0.0                                 # never crashes
s = R.summarize_attempt(nodes, nodes[1], "flag not met: title still Untitled", res)
assert "verified 1/2" in s and "save as a.txt" in s and "press x1" in s and "click x1" in s

# 2) selection: best two + most recent, duplicates merged, best last
atts = [{"round": 1, "score": 0.2, "summary": "A"}, {"round": 2, "score": 0.7, "summary": "B"},
        {"round": 3, "score": 0.5, "summary": "C"}, {"round": 4, "score": 0.1, "summary": "D"},
        {"round": 5, "score": 0.6, "summary": "B"}]                     # same plan as round 2
chosen = R.select_attempts(atts)
assert [a["summary"] for a in chosen] == ["D", "C", "B"], chosen         # recent D, best B and C; best last
assert [a["round"] for a in chosen if a["summary"] == "B"] == [2]        # duplicate keeps the higher score
assert R.select_attempts([]) == [] and R.attempts_block([]) == ""
block = R.attempts_block(atts)
assert block.index("score 0.10") < block.index("score 0.50") < block.index("score 0.70")
assert "Do not repeat an approach that scored low" in block

# 3) the director scores the failed round, passes the history to the planner and keeps it in state
seen = {}
def fake_chat(system, user, **k):
    seen["user"] = user
    return [{"node": "Notepad: save with the keyboard", "app": "Notepad", "worker": "native",
             "flag": "title bar shows a.txt", "steps": ["press ctrl+shift+s", "type a.txt", "press enter"]}]
llm.chat_json = fake_chat
state = {"goal": "open Notepad and save it as a.txt", "status": "replan", "plan_round": 1, "replans": 1,
         "current_node_idx": 2, "round_start_idx": 0, "attempts": [],
         "nodes": nodes, "sub_results": [{"status": "verified"}, res],
         "failed_node": nodes[1], "replan_reason": "flag not met: title still Untitled"}
out = D.director_node(state)
assert out["status"] == "delegating" and out["round_start_idx"] == 1 and len(out["attempts"]) == 1
assert out["attempts"][0]["score"] == 0.65 and out["attempts"][0]["round"] == 1
assert "Earlier attempts" in seen["user"] and "score 0.65" in seen["user"]

# round 2 fails too: both rounds are in the next prompt, best last
state2 = {**state, **out, "status": "replan", "replans": 2, "current_node_idx": 2,
          "sub_results": out["sub_results"] + [{"actions": []}],
          "failed_node": out["nodes"][1], "replan_reason": "flag not met: still no a.txt"}
out2 = D.director_node(state2)
assert [a["round"] for a in out2["attempts"]] == [1, 2]
u = seen["user"]
assert u.index("attempt 2 (score 0.00)") < u.index("attempt 1 (score 0.65)"), u
print("test_replan_history OK")
