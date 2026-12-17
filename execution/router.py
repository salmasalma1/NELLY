
"""
Execution router: one approved ExecutionRequest in, one ExecutionResult out.

Choose the backend -> check its actions and scope -> acquire its locks
-> persist action intent -> execute exactly once -> persist the outcome.

- Runs AFTER the safety gate; it never replaces it.
- Exactly one backend receives a request.
- No fallback or automatic retry.
- The executor's result is returned unchanged.
- Executor exceptions propagate to the caller.
- A refusal here means nothing was sent.
"""

from execution.backends import BACKENDS, backend_for
from execution.resources import LOCKS, ResourceBusy, ResourceCancelled
from graph import control

LOCK_TIMEOUT_S = 60.0


def _refused(req: dict, code: str, why: str, status: str = "blocked") -> dict:
    return {
        "action_id": req.get("action_id"),
        "task_id": req.get("task_id"),
        "status": status,
        "verification_status": "not_verified",
        "strategy_used": "none",
        "duration_ms": 0,
        "output": {
            "dry_run": False,
            "reject_code": code,
        },
        "error": f"{code}: {why}",
        "screenshot_after_ref": None,
    }


def _persist_outcome_safely(
    req: dict,
    executor_name: str,
    result: dict = None,
    unknown: bool = False,
) -> None:
    """Record the outcome without changing the executor's return behavior."""

    try:
        from persistence.action_store import record_action_outcome

        record_action_outcome(
            req,
            executor_name,
            result=result,
            unknown=unknown,
        )

    except Exception as exc:
        # The action may already have happened. Never retry it because
        # outcome persistence failed; log the problem for investigation.
        print(
            "[persistence] WARNING: could not record action outcome "
            f"({type(exc).__name__}: {exc})"
        )


def execute(
    req: dict,
    executors: dict,
    *,
    backends=BACKENDS,
    locks=LOCKS,
    timeout: float = None,
) -> dict:
    """
    executors: backend name -> execute(request) function.

    The caller supplies the executor, so the existing NELLY_EXECUTOR
    selection remains in the worker.
    """

    strategy = req.get("strategy")
    backend = backend_for(strategy, backends)

    if backend is None or backend.name not in executors:
        return _refused(
            req,
            "backend_unavailable",
            f"no execution backend for strategy {strategy!r}",
        )

    action = str(req.get("action_type") or "").lower()

    if backend.actions is not None and action not in backend.actions:
        return _refused(
            req,
            "action_not_supported",
            f"the {backend.name} backend has no action {action!r}",
        )

    why = backend.scope(req) if backend.scope else None

    if why:
        return _refused(
            req,
            "outside_backend_scope",
            f"{backend.name}: {why}",
        )

    try:
        with locks.hold(
            backend.resources(req),
            timeout=LOCK_TIMEOUT_S if timeout is None else timeout,
            cancelled=control.cancelled,
        ):
            # Persist intent immediately before dispatch.
            # If this fails, the executor must NOT run.
            from persistence.action_store import record_action_intent

            record_action_intent(req, backend.name)

            try:
                result = executors[backend.name](req)

            except BaseException:
                # The executor may have partially acted before raising.
                # Record uncertainty and propagate the original exception.
                _persist_outcome_safely(
                    req,
                    backend.name,
                    unknown=True,
                )
                raise

            _persist_outcome_safely(
                req,
                backend.name,
                result=result,
            )

            # Preserve the original executor result object.
            return result

    except ResourceBusy as exc:
        return _refused(
            req,
            "resource_busy",
            str(exc),
        )

    except ResourceCancelled:
        return _refused(
            req,
            "stopped",
            "stopped while waiting for another action to finish",
            status="cancelled",
        )
