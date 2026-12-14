"""
PLAN CHECK — runs once after the director, BEFORE anything touches the machine.
Question: does this plan do what the user asked — all of it, and nothing more?

Same honesty rule as the verifier: with no model it does not pretend. It lets the plan through
marked method="skipped" so the audit shows the plan was never really checked.
"""
import json
import os

import llm
from graph.state import AgentState

MAX_PLAN_RETRIES = 1          # one re-plan costs one more LLM call; more is a loop, not a fix

SYSTEM = """You review the PLAN of a desktop automation agent BEFORE it runs.
You get the user's request and the plan (an ordered list of nodes: app, steps, completion flag).
Judge only these:
1. COVERAGE: every part of the request is done by some node. List anything missing.
2. NO EXTRAS: no node does something the user did not ask for (especially sending, deleting,
   paying, installing). List anything extra.
3. ORDER: a node never needs a result that a LATER node produces.
4. CHECKABLE: each completion flag is something visible on screen, not "done".
If you are unsure, ok=false and say why. Answer ONLY JSON:
{"ok": true/false, "missing": [], "extra": [], "reason": "short"}"""


def check_plan(goal: str, nodes: list) -> dict:
    if os.getenv("NELLY_PLAN_CHECK", "").lower() in ("off", "0", "no"):
        # The user turned the check off: say so. The plan runs UNCHECKED (method "skipped", never "llm").
        return {"ok": True, "method": "skipped", "reason": "disabled_by_NELLY_PLAN_CHECK",
                "missing": [], "extra": []}
    try:
        from gateway.performance import component
        with component("plan_check"):
            out = llm.chat_json(SYSTEM, f"User request: {goal}\n\nPlan:\n{json.dumps(nodes, ensure_ascii=False, indent=1)}")
    except llm.LLMUnavailable:
        return {"ok": True, "method": "skipped", "reason": "no_model_plan_not_checked",
                "missing": [], "extra": []}
    except llm.LLMError:
        raise
    except Exception as e:                                    # noqa: BLE001
        why = f"plan_check_error:{type(e).__name__}: {str(e)[:200]}"
        print(f"[plan] check SKIPPED, the plan runs unchecked ({why})")
        return {"ok": True, "method": "skipped", "reason": why, "missing": [], "extra": []}
    if not isinstance(out, dict) or "ok" not in out:
        return {"ok": True, "method": "skipped", "reason": "plan_check_unparseable",
                "missing": [], "extra": []}
    return {"ok": bool(out["ok"]), "method": "llm", "reason": out.get("reason") or "",
            "missing": out.get("missing") or [], "extra": out.get("extra") or []}


def plan_check_node(state: AgentState) -> dict:
    try:
        verdict = check_plan(state.get("goal", ""), state.get("nodes") or [])
    except llm.LLMError as e:
        status = {"rate_limit": "provider_rate_limited", "auth": "provider_auth_error",
                  "timeout": "provider_unavailable", "connection": "provider_unavailable"}.get(e.kind, "provider_unavailable")
        return {"status": "failed", "task_outcome": status,
                "provider_failure": {"kind": e.kind, "status": status, "status_code": e.status_code,
                                     "retry_after_seconds": e.retry_after_seconds},
                "retry_after_seconds": e.retry_after_seconds, "error": str(e)}
    if verdict["ok"]:
        return {"status": "delegating", "plan_verdict": verdict}

    why = f"plan does not match the request. missing={verdict['missing']} extra={verdict['extra']} ({verdict['reason']})"
    retries = state.get("plan_check_retries", 0)
    if retries < MAX_PLAN_RETRIES:
        # Nothing has run yet, so the director re-plans the WHOLE plan (its replan branch with
        # current_node_idx=0 keeps nothing). This does not spend the execution `replans` budget.
        return {"status": "replan", "plan_verdict": verdict, "plan_check_retries": retries + 1,
                "replan_reason": why, "failed_node": None}
    return {"status": "escalate", "plan_verdict": verdict, "requires_user": True,
            "escalation_reason": why}
