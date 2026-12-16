"""
End-of-task report: what really happened, in the user's language.

It only restates the final state. It never upgrades it: `dry_run` is not "done",
`escalated` is a question for the user, and `completed` is said only when the state says so.
"""

from graph.node_status import latest_checks

T = {
    "ar": {
        "completed": "تم. كل خطوة اتأكدت من الشاشة.",
        "completed_structural": "الخطوات اتنفذت، بس التحقق كان هيكلي: ما اتأكدتش من الشاشة إن كل خطوة نجحت فعلًا.",
        "dry_run": "المهمة ما اتنفذتش فعليًا: التنفيذ كان تجريبي (dry run) ومفيش حاجة اتعملت على الجهاز.",
        "failed": "المهمة فشلت: {why}",
        "escalated": "المهمة واقفة ومحتاجة قرارك: {why}",
        "escalated_ask": "وقفت ومحتاجة ردك عشان أكمل.",
        "denied": "وقفت: ما وافقتش على الخطوة دي، فما اتنفذتش.",
        "cancelled": "المهمة اتوقفت زي ما طلبت.",
        "incomplete": "المهمة ما خلصتش ومفيش دليل على إنها اتعملت.",
        "nodes": "الأهداف الفرعية",
        "found": "اللي لقيته",
        "ask": "{q}",
        "retry_q": "المهمة وقفت: {why}. أعيد المحاولة، أتخطى الخطوة دي، ولا تكمّلي إنتي؟",
        "unknown": "غير معروف",
    },
    "en": {
        "completed": "Done. Every step was checked on the screen.",
        "completed_structural": "The steps ran, but the check was structural only: I did not confirm on the screen "
                                "that each step really worked.",
        "dry_run": "Not actually done: this was a dry run, nothing happened on the machine.",
        "failed": "I could not do the task: {why}",
        "escalated": "I stopped because I need your decision: {why}",
        "escalated_ask": "I stopped and need your answer to go on.",
        "denied": "Stopped: you said no to this step, so I did not do it.",
        "cancelled": "Stopped, as you asked.",
        "incomplete": "The task did not finish and there is no proof it was done.",
        "nodes": "Sub-goals",
        "found": "What I found",
        "ask": "{q}",
        "retry_q": "The task stopped: {why}. Retry, skip this step, or take over?",
        "unknown": "unknown",
    },
}


def _question(t: dict, why: str) -> str:
    """A question the planner asked is passed through as is; anything else gets a standard one."""
    marker = "need your input:"
    if why.lower().startswith(marker):
        return why[len(marker):].strip()
    return t["retry_q"].format(why=why)


def screen_checked(state: dict) -> bool:
    """True only when EVERY node of the final plan was confirmed by a check that looked at the screen.

    The structural rule verifier proves wiring, not results (`semantic: False`), so it never earns the words
    "checked on the screen". No nodes, or a node without a passing semantic check, means False."""
    checks = latest_checks(state.get("nodes") or [], state.get("verifications") or [])
    return bool(checks) and all(v and v.get("passed") and v.get("semantic") is True for v in checks)


def final_report(state: dict) -> dict:
    lang = state.get("language") if state.get("language") in T else "en"
    t = T[lang]
    status = state.get("status") or "unknown"
    esc = state.get("escalation") or {}
    why = esc.get("reason") or state.get("escalation_reason") or state.get("error") or t["unknown"]
    key = status if status in t else "incomplete"
    on_screen = status == "completed" and screen_checked(state)
    if status == "completed" and not on_screen:
        key = "completed_structural"                  # never claim a screen check that did not happen
    headline = t[key].format(why=why) if "{why}" in t[key] else t[key]

    nodes = [{"node": n.get("node"), "app": n.get("app"), "status": n.get("status", "pending")}
             for n in (state.get("nodes") or [])]
    needs_user = status == "escalated" and bool(state.get("requires_user", True))
    if needs_user:
        headline = t["escalated_ask"]                 # the reason is in the question; say it once, not twice
    return {
        "status": status,
        "headline": headline,
        "language": lang,
        "checked_on_screen": on_screen,
        "nodes": nodes,
        "needs_user": needs_user,
        "question": _question(t, why) if needs_user else None,
        "found": [{"text": r["found_text"], "site": r.get("found_site")} for r in state.get("sub_results") or []
                  if r.get("found_text") and r.get("status") == "completed"],
        "approvals": [a for a in (state.get("actions") or []) if a.get("approval_scope")],
    }


def render(report: dict) -> str:
    """Plain text for the terminal (or for text-to-speech later)."""
    t = T[report["language"]]
    lines = [report["headline"]]
    if report.get("found"):
        lines.append(f"{t['found']}:")
        lines += [f"  - {f['text']}" + (f" ({f['site']})" if f.get("site") else "") for f in report["found"]]
    if report["nodes"]:
        lines.append(f"{t['nodes']}:")
        lines += [f"  - {n['node']}: {n['status']}" for n in report["nodes"]]
    if report["question"]:
        lines.append(t["ask"].format(q=report["question"]))
    return "\n".join(lines)
