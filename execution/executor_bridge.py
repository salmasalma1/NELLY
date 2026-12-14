"""
Bridge to the desktop executor (execution/desktop/). Translation only: no executor logic lives here.

    execute(request: dict) -> dict      # request = our 03_ExecutionRequest, result = our 04_ExecutionResult
    live_requested() -> bool            # same switch as execution/desktop_adapter.py

Our request  -> the desktop executor's ToolCall:
    action_id          -> call_id (the result's action_id is ALWAYS the request's action_id)
    action_type        -> tool     (click -> click_element, type -> type_text, press -> press_keys, open_app -> open_app)
    parameters         -> args     (text / clear_first, keys, app -> name)
    target_element_id  -> target_element_id
    application        -> app      (the desktop executor refuses click / type / press without one: no_application)

The desktop executor's ActionResult -> our result (status words from our 04 schema, so the worker treats refusals as failures):
    ok -> success, blocked -> blocked (+ reject_code), skipped -> cancelled, error -> failed (executor_error)
    reject_code is the code before the first ':' in the desktop executor's error, e.g. "wrong_window: focus_guard: ...".
    It is returned at the top level and in output.reject_code (where the worker reads it); the desktop executor's own
    status and fields go into `evidence`. Typed text is never written to the result.

DRY RUN IS THE DEFAULT: the desktop executor's DryRunExecutor runs unless NELLY_LIVE_INPUT=1 (and NELLY_DRY_RUN is not set).
Only then is the desktop executor's DesktopExecutor used, and it checks NELLY_LIVE_INPUT again itself.

Needs the vision package (contracts, nelly_vision). This module imports neither at import time; without them
execute() returns a failed result (reject_code executor_unavailable) and require() stops the program with a clear
message. Nothing else in delegator imports this module unless NELLY_EXECUTOR=desktop.
"""
import importlib.util
import os
import threading
import time

from graph import control

TOOLS = {"click": "click_element", "double_click": "double_click_element", "type": "type_text", "press": "press_keys", "scroll": "scroll", "open_app": "open_app"}
SUPPORTED = tuple(TOOLS)
STATUS = {"ok": "success", "blocked": "blocked", "skipped": "cancelled", "error": "failed"}
STRATEGY = {True: "desktop_executor_dryrun", False: "desktop_executor"}
VISION_PACKAGES = ("contracts", "nelly_vision")
EXECUTOR_MISSING = "NELLY_EXECUTOR=desktop needs the vision package (contracts, nelly_vision) installed"

_executors = {}                 # one instance of each, created on first use (the desktop one remembers launches)


def supported_actions() -> tuple[str, ...]:
    """Actions with an actual desktop-executor ToolCall translation."""
    return SUPPORTED


class DesktopExecutorUnavailable(SystemExit):
    """Raised by require(). A SystemExit, so the program stops with just the message, not a traceback."""


def available() -> bool:
    """The vision packages can be imported here. Looks only (find_spec), imports nothing."""
    for name in VISION_PACKAGES:
        try:
            if importlib.util.find_spec(name) is None:
                return False
        except (ImportError, ValueError):
            return False
    return True


def require() -> None:
    """Stop with a clear message when the vision package is missing (used by the NELLY_EXECUTOR switch)."""
    if not available():
        raise DesktopExecutorUnavailable(EXECUTOR_MISSING)


def live_requested() -> bool:
    """Real mouse and keyboard only when asked for, in writing: NELLY_LIVE_INPUT=1 (and NELLY_DRY_RUN not set)."""
    on = lambda k: os.getenv(k, "").strip().lower() in ("1", "true", "yes")          # noqa: E731
    return on("NELLY_LIVE_INPUT") and not on("NELLY_DRY_RUN")


class _ControlStop(threading.Event):
    """The desktop executor checks stop.is_set() before every input event; our stop switch is graph.control. One flag for both."""
    def is_set(self):
        return super().is_set() or control.cancelled()


def _coords():
    """Create the coordinate manager with a finite, positive observation-age budget."""
    import math
    from nelly_vision.coordinates import CoordinateManager
    try:
        max_age = float(os.getenv("NELLY_MAX_OBS_AGE", "15"))
    except (TypeError, ValueError, OverflowError):
        max_age = 15.0
    if not math.isfinite(max_age) or max_age <= 0:
        max_age = 15.0
    return CoordinateManager(max_age_s=max_age)


def _executor(dry: bool):
    key = "dry" if dry else "desktop"
    if key not in _executors:
        if dry:
            from execution.desktop.executor_dryrun import DryRunExecutor        # noqa: PLC0415
            _executors[key] = DryRunExecutor()
        else:
            from execution.desktop.executor_desktop import DesktopExecutor      # noqa: PLC0415
            _executors[key] = DesktopExecutor(coords=_coords())               # F7: our age limit, the desktop executor's rule
    return _executors[key]


def _result(req, status, t0, dry, *, reject_code=None, error=None, evidence=None):
    output = {"dry_run": bool(dry and status == "success"), "reject_code": reject_code}
    ev = {"executor": "desktop", "mode": "dry_run" if dry else "live"}
    ev.update(evidence or {})
    if ev.get("screen_point") is not None:
        output["screen_point"] = list(ev["screen_point"])
    return {"action_id": req.get("action_id"), "task_id": req.get("task_id"), "status": status,
            "reject_code": reject_code, "evidence": ev, "verification_status": "not_verified",
            "strategy_used": STRATEGY[bool(dry)], "duration_ms": int((time.time() - t0) * 1000),
            "output": output, "error": error, "screenshot_after_ref": None}


def to_tool_call(req: dict):
    """Translate and validate the frozen request before constructing the desktop executor's ToolCall."""
    from contracts import ToolCall
    if not isinstance(req, dict):
        raise ValueError("bad_request", "request must be an object")
    action = str(req.get("action_type") or "").lower()
    tool = TOOLS.get(action)
    if tool is None:
        raise ValueError("unsupported_action", f"{action!r} has no desktop-executor tool ({sorted(TOOLS)})")
    if not req.get("action_id"):
        raise ValueError("bad_request", "the request has no action_id")
    params = req.get("parameters") or {}
    if not isinstance(params, dict):
        raise ValueError("bad_request", "parameters must be an object")
    app = req.get("application")
    if tool == "type_text":
        value = params.get("text")
        if not isinstance(value, str) or len(value) > 100000 or "\x00" in value:
            raise ValueError("bad_request", "type requires text of at most 100000 characters and no NUL byte")
        args = {"text": value}
        if params.get("clear_first"):
            args["clear_first"] = True
    elif tool == "press_keys":
        aliases = {"control": "ctrl", "return": "enter", "escape": "esc"}
        allowed = {"ctrl", "alt", "shift", "win", "winleft", "enter", "tab", "esc", "backspace", "delete",
                   "space", "up", "down", "left", "right", "home", "end", "pageup", "pagedown",
                   *{f"f{i}" for i in range(1, 13)}, *set("abcdefghijklmnopqrstuvwxyz0123456789")}
        raw = params.get("keys")
        if not isinstance(raw, list) or not raw or len(raw) > 4:
            raise ValueError("bad_request", "press requires a list of one to four keys")
        keys = [aliases.get(str(k).strip().lower(), str(k).strip().lower()) for k in raw]
        if any(k not in allowed for k in keys) or len(set(keys)) != len(keys):
            raise ValueError("bad_request", "press contains an unsupported or duplicate key")
        args = {"keys": keys}
    elif tool == "scroll":
        direction = str(params.get("direction") or "").lower()
        if direction not in ("up", "down", "left", "right"):
            raise ValueError("bad_request", f"scroll direction {direction!r} must be up, down, left or right")
        if not req.get("target_element_id"):
            raise ValueError("bad_request", "scroll needs a grounded element")
        try:
            amount = int(params.get("amount") if params.get("amount") is not None else 5)
        except (TypeError, ValueError, OverflowError):
            amount = 5
        args = {"direction": direction, "amount": max(1, min(15, amount))}
    elif tool == "open_app":
        app = params.get("app") or app
        if not isinstance(app, str) or not app.strip():
            raise ValueError("bad_request", "open_app requires an app name")
        args = {"name": app.strip()}
    else:
        args = {}
    if os.getenv("NELLY_MOCK_LIVE_PROFILE", "").strip().lower() == "restricted_mock_live":
        args["_nelly_restricted_mock_live"] = True
        args["_nelly_session_id"] = str(req.get("session_id") or "")
        args["_nelly_task_id"] = str(req.get("task_id") or "")
    try:
        call = ToolCall(call_id=str(req["action_id"]), tool=tool, args=args,
                        target_element_id=req.get("target_element_id"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError("bad_request", f"not a valid desktop-executor ToolCall: {type(exc).__name__}") from None
    return call, app


def _observation(req: dict):
    """Resolve exactly the observation named by the request; never borrow an unrelated last frame."""
    supplied = req.get("observation")
    oid = req.get("observation_id")
    target_id = req.get("target_element_id")
    if isinstance(supplied, dict):
        supplied_id = supplied.get("screenshot_id")
        if oid is None or supplied_id != oid:
            return None, ("observation_mismatch", "the supplied observation does not match the request screenshot_id")
        if target_id and not any(isinstance(e, dict) and e.get("id") == target_id
                                 for e in (supplied.get("elements") or [])):
            return None, ("no_target_element", f"target {target_id!r} is not in the supplied observation")
        return supplied, None

    if oid is None:
        return None, ("observation_mismatch", "request has no observation_id; a live action needs an exact screenshot reference")
    from vision import vision_adapter
    last_box = getattr(vision_adapter, "_last", None)
    last = last_box[0] if isinstance(last_box, (list, tuple)) and last_box else None
    if not isinstance(last, dict):
        return None, ("observation_mismatch", "there is no current vision observation to bind")
    last_id = last.get("screenshot_id")
    if oid != last_id:
        return None, ("observation_mismatch", f"observation {oid!r} is not the last one seen: re-perceive")
    obs = last.get("observation")
    obs = obs.model_dump(mode="json") if hasattr(obs, "model_dump") else obs
    if not isinstance(obs, dict):
        return None, ("observation_mismatch", "the last vision observation payload is invalid")
    if target_id and not any(isinstance(e, dict) and e.get("id") == target_id
                             for e in (obs.get("elements") or [])):
        return None, ("no_target_element", f"target {target_id!r} is not in the last observation")
    return obs, None


def from_action_result(req: dict, res, t0: float, dry: bool) -> dict:
    """Do not report success unless the desktop executor returned the exact call_id we dispatched."""
    reported = getattr(res, "status", None)
    returned_id = getattr(res, "call_id", None)
    matches = returned_id == str(req.get("action_id"))
    error = getattr(res, "error", None)
    code = None
    if not matches:
        code, reported = "result_mismatch", "error"
        error = f"the desktop executor result call_id {returned_id!r} does not match request action_id {req.get('action_id')!r}"
        status = "failed"
    else:
        status = STATUS.get(reported, "failed")
        if reported == "blocked":
            code = (error or "").split(":", 1)[0].strip() or "blocked"
        elif reported == "error" or reported not in STATUS:
            code = "executor_error"
    point = getattr(res, "screen_point", None)
    evidence = {"executor_status": reported, "call_id": returned_id, "tool": getattr(res, "tool", None),
                "before_id": getattr(res, "before_id", None), "after_id": getattr(res, "after_id", None),
                "target_element_id": getattr(res, "target_element_id", None),
                "screen_point": list(point) if point else None, "call_id_matches": matches}
    return _result(req, status, t0, dry, reject_code=code, error=error, evidence=evidence)


def execute(req: dict) -> dict:
    t0 = time.time()
    dry = not live_requested()
    if not available():
        return _result(req, "failed", t0, dry, reject_code="executor_unavailable", error=EXECUTOR_MISSING)
    if control.cancelled():
        return _result(req, "cancelled", t0, dry, error="stopped before acting")
    try:
        call, app = to_tool_call(req)
    except ValueError as e:
        code, text = (e.args + ("",))[:2]
        return _result(req, "failed", t0, dry, reject_code=code, error=text)
    observation, rejected = _observation(req)
    if rejected:
        return _result(req, "failed", t0, dry, reject_code=rejected[0], error=rejected[1])
    restricted = os.getenv("NELLY_MOCK_LIVE_PROFILE", "").strip().lower() == "restricted_mock_live"
    if restricted and call.tool != "open_app":
        from execution import notepad_scope
        ctx = req.get("execution_context") if isinstance(req.get("execution_context"), dict) else {}
        ok, why, _kind = notepad_scope.verify_window(str(req.get("session_id") or ""), ctx.get("window"))
        if not ok:
            return _result(req, "blocked", t0, dry, reject_code="notepad_scope", error=why)
    if call.target_element_id:
        # F1: the target must lie inside the named app's window (product guard, also for direct callers)
        from vision.target_guard import REASON, check_target                     # noqa: PLC0415
        element = next((e for e in (observation or {}).get("elements") or []
                        if isinstance(e, dict) and e.get("id") == call.target_element_id), None)
        if element is None:
            return _result(req, "failed", t0, dry, reject_code="no_target_element",
                           error=f"target {call.target_element_id!r} is missing from the bound observation")
        inside, why_not = check_target(element, observation, app, live=not dry)
        if not inside:
            return _result(req, "blocked", t0, dry, reject_code=REASON, error=why_not)
    try:
        executor = _executor(dry)
        res = executor.execute(call, observation=observation, stop=_ControlStop(), app=app)
    except Exception as e:                                                    # noqa: BLE001
        return _result(req, "failed", t0, dry, reject_code="executor_error", error=f"{type(e).__name__}: {e}")
    result = from_action_result(req, res, t0, dry)
    if restricted and call.tool == "open_app" and result.get("status") == "success" and not dry:
        from execution import notepad_scope
        note = (getattr(executor, "log", [])[-1] or {}).get("note", "")
        ok, why = notepad_scope.bind_foreground(str(req.get("session_id") or ""), newly_launched=note.startswith("launched"))
        if not ok:
            result.update(status="failed", reject_code="notepad_bind_failed", error=why)
    if restricted and not dry:
        from execution import notepad_scope
        notepad_scope.record_success(req, execution_ok=result.get("status") == "success")
    return result
