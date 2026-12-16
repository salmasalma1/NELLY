"""
Execution router: one approved ExecutionRequest in, one ExecutionResult out.

    choose the backend (execution/backends.py) -> check its actions and scope -> take its locks -> run it ONCE

  * it runs AFTER the safety gate and never replaces it
  * exactly one backend ever sees a request. A refusal, a failure or an exception is final here: there is no second
    try on another backend, because the first may already have done part of the work. Only a new plan can change it
  * the executor's answer is returned as it is; an exception from it goes to the caller as before
  * a refusal made here means nothing was sent: status "blocked" (or "cancelled"), strategy_used "none"
"""
from execution.backends import BACKENDS, backend_for
from execution.resources import LOCKS, ResourceBusy, ResourceCancelled
from graph import control

LOCK_TIMEOUT_S = 60.0                    # longer than one action takes; reached only when something is stuck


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
    if backend.actions is not None and action not in backend.actions:
        return _refused(req, "action_not_supported", f"the {backend.name} backend has no action {action!r}")
    why = backend.scope(req) if backend.scope else None
    if why:
        return _refused(req, "outside_backend_scope", f"{backend.name}: {why}")
    try:
        with locks.hold(backend.resources(req), timeout=LOCK_TIMEOUT_S if timeout is None else timeout,
                        cancelled=control.cancelled):
            return executors[backend.name](req)
    except ResourceBusy as e:
        return _refused(req, "resource_busy", str(e))
    except ResourceCancelled:
        return _refused(req, "stopped", "stopped while waiting for another action to finish", status="cancelled")
