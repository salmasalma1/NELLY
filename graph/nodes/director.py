from graph.state import AgentState
from graph import node_status as ns
from planner import plan_task
from reasoning import PlanError, score_attempt, summarize_attempt


def _this_attempt(state: AgentState, done: int) -> dict:
    """Scored summary of the plan round that just failed (for the re-plan history)."""
    nodes = state.get("nodes") or []
    start = min(int(state.get("round_start_idx", 0) or 0), done)
    round_nodes = nodes[start:]
    results = state.get("sub_results") or []
    failed_result = results[done] if len(results) > done else state.get("last_sub_result")
    return {"round": state.get("plan_round", 1),
            "score": score_attempt(round_nodes, failed_result),
            "summary": summarize_attempt(round_nodes, state.get("failed_node"), state.get("replan_reason"),
                                         failed_result)}


def _replan_context(state: AgentState, done: int, attempts: list = None) -> dict:
    """What the planner needs to fix ONE failed step instead of starting over."""
    nodes = state.get("nodes") or []
    return {
        "reason": state.get("replan_reason"),
        "failed_node": state.get("failed_node"),
        "completed_nodes": nodes[:done],        # already done and verified: do not redo
        "attempt": state.get("replans", 0),
        "attempts": attempts or [],             # scored earlier rounds (best two + most recent are shown)
    }


def _renumber(nodes: list) -> list:
    out = []
    for i, n in enumerate(nodes):
        n = dict(n)
        n["id"] = f"n{i + 1}"
        n["depends_on"] = [f"n{i}"] if i else []
        out.append(n)
    return out


def _plan_failed(e: PlanError) -> dict:
    """No plan is better than a made-up one. A question for the user goes to escalate."""
    if e.clarify:
        return {"status": "escalate", "task_outcome": "needs_user_input", "requires_user": True,
                "escalation_reason": f"need your input: {e.clarify}"}
    if e.provider_failure:
        return {"status": "failed", "provider_failure": e.provider_failure,
                "task_outcome": e.provider_failure["status"], "retry_after_seconds": e.provider_failure.get("retry_after_seconds"),
                "error": str(e)}
    return {"status": "failed", "task_outcome": "planner_failed", "error": str(e)}


def director_node(state: AgentState) -> dict:
    goal = state.get("goal", "")
    if not goal or not goal.strip():
        return {"status": "failed", "error": "empty task"}

    # The freshest screen we have is `grounding`; `last_vision_result` is never set by the graph.
    vision = state.get("grounding") or state.get("last_vision_result")

    # ---- REPLAN: keep what already passed, re-plan only from the failed step ----
    if state.get("status") == "replan":
        # delegate already advanced current_node_idx, so the node that failed is idx-1.
        done = max(0, int(state.get("current_node_idx", 1)) - 1)
        old_nodes = state.get("nodes") or []
        kept_nodes = old_nodes[:done]
        kept_results = (state.get("sub_results") or [])[:done]
        try:
            attempts = (state.get("attempts") or []) + [_this_attempt(state, done)]
        except Exception:                                   # noqa: BLE001  (history must never block a re-plan)
            attempts = list(state.get("attempts") or [])

        try:
            from gateway.performance import component, timed
            with component("director"), timed("director.replan", {"attempt": state.get("replans", 0)}):
                new_nodes = plan_task(goal, vision_ctx=vision, memory_ctx=kept_results,
                                      replan_ctx=_replan_context(state, done, attempts))
        except PlanError as e:
            return _plan_failed(e)
        rnd = state.get("plan_round", 1)
        # the failed node and everything after it never completed: keep them, marked superseded
        replaced = [ns.set_status(n, ns.SUPERSEDED, f"replan round {rnd + 1}", rnd) for n in old_nodes[done:]]
        nodes = _renumber(kept_nodes + ns.fresh(new_nodes))   # new plan ids restart at n1: keep ids unique
        return {
            "status": "delegating",
            "nodes": nodes,
            "current_node_idx": done,           # resume at the first NEW node
            "sub_results": kept_results,
            "total_steps": len(nodes),
            "plan_round": rnd + 1,
            "superseded_nodes": (state.get("superseded_nodes") or []) + replaced,
            "attempts": attempts,
            "round_start_idx": done,
        }

    # ---- FIRST PLAN ----
    try:
        from gateway.performance import component, timed
        with component("director"), timed("director.plan"):
            nodes = plan_task(goal, vision_ctx=vision, memory_ctx=state.get("sub_results"))
    except PlanError as e:
        return _plan_failed(e)
    nodes = ns.fresh(nodes)
    return {"status": "delegating", "nodes": nodes, "current_node_idx": 0,
            "sub_results": [], "total_steps": len(nodes), "plan_round": 1, "attempts": [], "round_start_idx": 0}
