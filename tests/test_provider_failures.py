"""Structured provider failure and conservative recovery checks."""
import os
import sys
import types

sys.path.insert(0, ".")
os.environ.setdefault("NELLY_DRY_RUN", "1")
os.environ["NELLY_PERSIST"] = "0"

import llm
from gateway.session import Session
from gateway.report import final_report
from graph.builder import route_after_plan_check, route_after_verify
from graph.nodes.director import _plan_failed
from graph.nodes import plan_check
from reasoning import PlanError


def test_429_is_provider_failure_not_user_question():
    failure = {"kind": "rate_limit", "status": "provider_rate_limited", "retry_after_seconds": 7}
    out = _plan_failed(PlanError("provider 429", provider_failure=failure))
    assert out["status"] == "failed"
    assert out["task_outcome"] == "provider_rate_limited"
    assert out["retry_after_seconds"] == 7
    report = final_report({**out, "language": "ar", "goal": "open Notepad", "actions": []})
    assert report["outcome"] == "provider_rate_limited" and report["needs_user"] is False
    assert "وصل لحد الطلبات" in report["headline"]
    assert route_after_plan_check({"status": "failed"}) == "end"
    assert route_after_verify({"status": "failed"}) == "finalize"
    old = llm.chat_json
    llm.chat_json = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        llm.LLMError("rate_limit", "provider rate limited", status_code=429, retry_after_seconds=7))
    os.environ.pop("NELLY_PLAN_CHECK", None)
    try:
        stopped = plan_check.plan_check_node({"goal": "open Notepad", "nodes": [{"node": "Notepad"}]})
        assert stopped["status"] == "failed"
        assert stopped["task_outcome"] == "provider_rate_limited"
        assert stopped["retry_after_seconds"] == 7
    finally:
        llm.chat_json = old


class RetryGraph:
    def __init__(self, actions=None):
        self.calls = []
        self.actions = actions or []

    def stream(self, init, config):
        self.calls.append((dict(init), config["configurable"]["thread_id"]))
        if len(self.calls) == 1:
            self.final = {**init, "status": "failed", "task_outcome": "provider_rate_limited",
                          "provider_failure": {"status": "provider_rate_limited"},
                          "retry_after_seconds": 60, "actions": list(self.actions)}
        else:
            self.final = {**init, "status": "dry_run", "nodes": [], "actions": []}
        yield {"test": {}}

    def get_state(self, _config):
        return types.SimpleNamespace(values=self.final)


def test_retry_is_explicit_and_only_before_any_desktop_actions():
    from vision import vision_adapter
    original = vision_adapter.warmup_async
    vision_adapter.warmup_async = lambda: None
    try:
        graph = RetryGraph()
        session = Session(graph=graph, approver=None)
        first = session._run("open Notepad", shown="open Notepad")
        task_id = first["report"]["task_id"]
        assert session.recovery["safe_to_retry"] is True
        assert session.retry_failed_task(task_id)["retry_after_seconds"] == 60
        session.recovery["retry_after_at"] = 0
        retry = session.retry_failed_task(task_id)
        assert retry["kind"] == "report"
        assert len(graph.calls) == 2
        assert graph.calls[0][1] != graph.calls[1][1]
        assert graph.calls[1][0]["retry_of"] == task_id

        unsafe = Session(graph=RetryGraph(actions=[{"action_id": "ran-once"}]), approver=None)
        failed = unsafe._run("open Notepad", shown="open Notepad")
        assert unsafe.recovery["safe_to_retry"] is False
        refused = unsafe.retry_failed_task(failed["report"]["task_id"])
        assert refused["kind"] == "info"
        assert len(unsafe.graph.calls) == 1
    finally:
        vision_adapter.warmup_async = original


test_429_is_provider_failure_not_user_question()
test_retry_is_explicit_and_only_before_any_desktop_actions()
print("OK provider failures")
