"""
Execution router: one approved ExecutionRequest in, one ExecutionResult out.

    choose the backend (execution/backends.py) -> check its actions and scope -> take its locks -> run it ONCE

  * it runs AFTER the safety gate and never replaces it
  * exactly one backend ever sees a request. A refusal, a failure or an exception is final here: there is no second
    try on another backend, because the first may already have done part of the work. Only a new plan can change it
  * the executor's answer is returned as it is; an exception from it goes to the caller as before
  * a refusal made here means nothing was sent: status "blocked" (or "cancelled"), strategy_used "none"
  * inside route_scope(selected_backend) a request for any other backend is refused ("backend_mismatch") before it is
    sent, and every request that IS sent is logged with the executor function that ran it. So a step routed to one
    backend can never run on the other, and the record of what ran comes from here, not from what is on the screen
"""
import contextvars
from contextlib import contextmanager

from execution.backends import BACKENDS, backend_for
from execution.resources import LOCKS, ResourceBusy, ResourceCancelled
from graph import control

LOCK_TIMEOUT_S = 60.0                    # longer than one action takes; reached only when something is stuck

_SCOPE = contextvars.ContextVar("nelly_route_scope", default=None)


@contextmanager
def route_scope(selected_backend: str):
    """The one backend the routing policy chose for a plan step. While it is open, execute() sends nothing to any
    other backend and logs what it did send:
        {"selected_backend", "dispatches": [{action_id, action_type, backend, executor_name, executor_function,
                                             status}], "refusals": [{action_id, action_type, backend, reject_code}]}"""
    scope = {"selected_backend": selected_backend, "dispatches": [], "refusals": []}
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def executor_identity(fn) -> tuple:
    """(module short name, "module.qualname") of the function that runs a request; bound methods by their class."""
    target = getattr(fn, "__func__", fn)
    module = getattr(target, "__module__", None) or type(fn).__module__
    name = getattr(target, "__qualname__", None) or getattr(target, "__name__", None) or type(fn).__qualname__
    return module.rsplit(".", 1)[-1], f"{module}.{name}"


def _refused(req: dict, code: str, why: str, status: str = "blocked") -> dict:
    return {"action_id": req.get("action_id"), "task_id": req.get("task_id"), "status": status,
            "verification_status": "not_verified", "strategy_used": "none", "duration_ms": 0,
            "output": {"dry_run": False, "reject_code": code}, "error": f"{code}: {why}",
            "screenshot_after_ref": None}


def execute(req: dict, executors: dict, *, backends=BACKENDS, locks=LOCKS, timeout: float = None) -> dict:
    """executors: backend name -> its execute(request) function. The caller passes them, so the NELLY_EXECUTOR
    choice (interim or desktop executor) stays where it is, in the worker."""
    strategy = req.get("strategy")
    backend = backend_for(strategy, backends)
    if backend is None or backend.name not in executors:
        return _refused(req, "backend_unavailable", f"no execution backend for strategy {strategy!r}")
    action = str(req.get("action_type") or "").lower()
    scope = _SCOPE.get()
    if scope is not None and backend.name != scope["selected_backend"]:
        scope["refusals"].append({"action_id": req.get("action_id"), "action_type": action, "backend": backend.name,
                                  "reject_code": "backend_mismatch"})
        return _refused(req, "backend_mismatch", f"this step was routed to the {scope['selected_backend']} backend; "
                                                 f"nothing is sent to the {backend.name} backend")
    if backend.actions is not None and action not in backend.actions:
        return _refused(req, "action_not_supported", f"the {backend.name} backend has no action {action!r}")
    why = backend.scope(req) if backend.scope else None
    if why:
        return _refused(req, "outside_backend_scope", f"{backend.name}: {why}")
    fn = executors[backend.name]
    try:
        with locks.hold(backend.resources(req), timeout=LOCK_TIMEOUT_S if timeout is None else timeout,
                        cancelled=control.cancelled):
            if scope is None:
                return fn(req)
            name, function = executor_identity(fn)
            record = {"action_id": req.get("action_id"), "action_type": action, "backend": backend.name,
                      "executor_name": name, "executor_function": function, "status": "exception"}
            scope["dispatches"].append(record)
            result = fn(req)
            record["status"] = result.get("status") if isinstance(result, dict) else "unknown"
            return result
    except ResourceBusy as e:
        return _refused(req, "resource_busy", str(e))
    except ResourceCancelled:
        return _refused(req, "stopped", "stopped while waiting for another action to finish", status="cancelled")
