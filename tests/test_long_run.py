"""A full plan (8 sub-goals) that needs a re-plan finishes: LangGraph's default limit of 25 visits crashed it."""
import os
import sys
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1", NELLY_VERIFIER="rule", NELLY_PLAN_CHECK="off")
try:
    import langgraph.graph                                              # noqa: F401
except ImportError:
    print("SKIP test_long_run.py: langgraph is not installed")
    sys.exit(0)
import graph.nodes.delegate as G                                        # noqa: E402
import graph.nodes.director as D                                        # noqa: E402
from graph.builder import build_graph                                   # noqa: E402

runs, rounds = [], []


def plan(task, vision_ctx=None, memory_ctx=None, replan_ctx=None):
    rounds.append(1)
    return [{"id": f"n{i}", "node": f"r{len(rounds)}-{i}", "app": "Notepad", "flag": "window shows x", "steps": ["s"]}
            for i in range(8)]


def worker(**k):
    runs.append(k["node"])
    if len(runs) in (8, 16):                                            # the last sub-goal of rounds 1 and 2 fails
        return {"node": k["node"], "status": "failed", "error": "boom", "steps_done": [], "actions": []}
    return {"node": k["node"], "status": "completed", "actions": [],
            "steps_done": [{"status": "success", "target": {"element_id": "e"}, "execution": {"action_type": "click"}}]}


D.plan_task, G.run_app_subgraph = plan, worker
g, cfg = build_graph(), {"configurable": {"thread_id": "t"}}
for _ in g.stream({"goal": "long task", "task_id": "t"}, config=cfg):
    pass
final = g.get_state(cfg).values
assert final["status"] == "completed" and len(rounds) == 3 and len(runs) == 24, (final["status"], len(rounds), len(runs))
print("OK")
