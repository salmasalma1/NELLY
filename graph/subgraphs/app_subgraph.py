
"""
Generic App Sub-Graph — Hamlet Worker.

Reusable for any app. Delegated by Main.
Calls the vision package through vision.vision_adapter when it is installed;
otherwise uses a loudly labelled FAKE screen.

Both go through vision.adapter so the worker sees ONE shape
(the vision package's ScreenObservation 0.3).
"""

from typing import TypedDict, Optional
import os
import time
import uuid
from persistence.action_store import (
    record_safety_decision,
    ActionPersistenceError,
)

try:
    from execution import desktop_adapter, router
    HAS_ADAPTER = True
except Exception:
    desktop_adapter = None
    HAS_ADAPTER = False

from vision.adapter import normalize, fake_observation, failed_context
from gateway.trace import look_summary
from vision.target_guard import check_target
from vision.validate import validate_observation
from vision import vision_adapter

import llm

from graph import control
from graph.action_decider import (
    decide_action,
    decide_next,
    foreign_window,
    app_running,
)
from graph.safety_port import (
    get_safety,
    classify,
    destructive_reason,
    proposal_hash,
    normalize_decision,
    APPROVED,
    NEEDS_USER_APPROVAL,
)


if HAS_ADAPTER and os.getenv(
    "NELLY_EXECUTOR", ""
).strip().lower() in ("desktop", "team1"):
    from execution import executor_bridge as desktop_adapter
    desktop_adapter.require()


class AppSubState(TypedDict, total=False):
    app: str
    node: str
    flag: str
    steps: list
    current_step: int
    status: str
    last_vision_result: Optional[dict]
    last_safety_decision: Optional[dict]
    error: Optional[str]


# ---- Vision ----

def perceive_screen(
    app: str,
    target: str,
    screenshot=None,
    scenario: str = None,
) -> dict:
    """
    Unified entry -> normalized screen context (quality gated).

    Vision installed:
        Real observation; a crash becomes needs_review.

    Vision not installed:
        FAKE screen, labelled fake in detector + warnings.
    """
    if not vision_adapter.available():
        ctx = normalize(
            fake_observation(app, target),
            source="fake",
            target=target,
        )

        live = (
            HAS_ADAPTER
            and desktop_adapter.live_requested()
            and os.getenv("NELLY_ALLOW_FAKE_VISION", "") != "1"
        )

        ctx["needs_review"] = live

        if live:
            ctx["warnings"].append(
                "fake vision with a live executor: refusing to act "
                "(unset NELLY_LIVE_INPUT)"
            )

        return ctx

    ignored = None

    if (
        screenshot is not None
        and HAS_ADAPTER
        and getattr(
            desktop_adapter,
            "live_requested",
            lambda: False,
        )()
    ):
        ignored, screenshot = screenshot, None

    t_look = time.time()

    try:
        raw = vision_adapter.observe(
            screenshot=screenshot,
            target=target,
        )
    except Exception as exc:
        print(
            f"[Vision] failed: {type(exc).__name__}: {exc}"
        )
        return failed_context(
            f"vision_error:{type(exc).__name__}: {exc}"
        )

    ok, errs = validate_observation(raw)

    ctx = normalize(
        raw,
        source="nelly_vision",
        target=target,
    )

    ctx["look_seconds"] = round(
        time.time() - t_look,
        1,
    )

    if ignored is not None:
        ctx["warnings"].append(
            f"live run: screenshot file ignored "
            f"({os.path.basename(str(ignored))}), "
            "live screen captured instead"
        )

    ctx["grounding"] = getattr(
        vision_adapter,
        "last_grounding",
        lambda: None,
    )()

    if not ok:
        print(f"[Vision] contract violation: {errs[:3]}")
        ctx["warnings"].append(
            f"contract_violation:{errs[:2]}"
        )
        ctx["needs_review"] = True

    return ctx


_dry_noted = [False]


def _note_dry_run():
    """Say it once, loudly: nothing is being clicked or typed."""
    if _dry_noted[0]:
        return

    _dry_noted[0] = True

    print(
        "[execution] DRY RUN — nothing is clicked or typed "
        "(set NELLY_LIVE_INPUT=1 to act for real)."
    )
    print(
        "            Steps are recorded as 'dry_run', "
        "never as 'success'."
    )


def _build_request(
    decision: dict,
    app: str,
    task_id: str,
    node_id: str = None,
    plan_id: str = None,
    round_number: int = None,
) -> dict:
    """
    Build the frozen ExecutionRequest.

    The node and plan metadata must be attached before router.execute()
    so the action intent is persisted against its originating plan node.
    """
    element = decision.get("element") or {}

    risk, reversible = classify(decision["action"])

    destructive = destructive_reason(
        decision["action"],
        decision.get("params"),
        (
            f"{element.get('text') or ''} "
            f"{element.get('description') or ''}"
        ),
        app=app,
    )

    req = {
        "action_id": str(uuid.uuid4()),
        "task_id": task_id,
        "execution_mode": desktop_adapter.execution_mode(),
        "node_id": node_id,
        "plan_id": plan_id,
        "round": round_number,
        "risk_level": risk,
        "reversible": reversible,
        "action_type": decision["action"],
        "target_element_id": element.get("id"),
        "target_stable_id": element.get("stable_id") or None,
        "parameters": decision["params"],
        "application": app,
        "strategy": "vision_fallback",
        "observation_id": decision.get("observation_id"),
    }

    if destructive:
        req["destructive"] = destructive

    return req


def _act(req: dict) -> dict:
    """
    Run an already-approved ExecutionRequest through the router.

    No adapter present -> neutral unexecuted record.
    """
    if not HAS_ADAPTER:
        return {
            "action_id": req["action_id"],
            "task_id": req["task_id"],
            "status": "unexecuted",
            "verification_status": "not_verified",
            "strategy_used": "none",
            "duration_ms": 0,
            "output": {
                "action_type": req["action_type"],
            },
            "error": "no execution adapter installed",
            "screenshot_after_ref": None,
        }

    res = router.execute(
        req,
        {"desktop": desktop_adapter.execute},
    )

    res.setdefault("output", {})["action_type"] = (
        req["action_type"]
    )

    return res


REGROUND_CODES = (
    "stale",
    "window_moved",
    "window_resized",
    "window_gone",
    "window_minimized",
    "off_window",
    "stale_target",
    "wrong_window",
    "occluded",
)


def reground_retries() -> int:
    try:
        return max(
            0,
            int(os.getenv("NELLY_REGROUND_RETRIES", "2")),
        )
    except ValueError:
        return 2


def find_retries() -> int:
    try:
        return min(
            10,
            max(0, int(os.getenv("NELLY_FIND_RETRIES", "3"))),
        )
    except ValueError:
        return 3


def _record_action(
    sub_result: dict,
    req: dict,
    verdict: dict,
    element: dict,
    exec_result: dict = None,
    ran: bool = False,
):
    """Record one proposed action with its plan-node metadata."""

    sub_result.setdefault("actions", []).append({
        "action_id": req["action_id"],
        "task_id": req["task_id"],
        "node_id": req.get("node_id"),
        "plan_id": req.get("plan_id"),
        "round": req.get("round"),
        "action_type": req["action_type"],
        "element_id": element.get("id"),
        "risk_level": (
            verdict.get("risk_level")
            or req.get("risk_level")
        ),
        "decision": verdict.get("decision"),
        "reason": verdict.get("reason"),
        "policy_id": verdict.get("policy_id"),
        "policy_mode": verdict.get("policy_mode"),
        "approval_id": verdict.get("approval_id"),
        "approval_scope": verdict.get("approval_scope"),
        "proposal_hash": verdict.get("proposal_hash"),
        "mock": verdict.get("mock"),
        "result_status": (
            (exec_result or {}).get("status")
            if ran else "not_run"
        ),
        "screenshot_ref": (
            (exec_result or {}).get("screenshot_after_ref")
            if ran else None
        ),
        "latency_ms": (
            (exec_result or {}).get("duration_ms")
            if ran else None
        ),
        "reject_code": (
            ((exec_result or {}).get("output") or {}).get(
                "reject_code"
            )
            if ran else None
        ),
        "keys": (
            list(
                (req.get("parameters") or {}).get("keys") or []
            ) or None
        ),
    })


KEYBOARD_ONLY = ("press",)

MAX_ACTIONS = int(os.getenv("NELLY_MAX_ACTIONS", "8"))
STUCK_AFTER = 3


def foreground_process():
    """Process name of the foreground window on Windows."""
    try:
        import psutil
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()

        if not hwnd:
            return None

        pid = win32process.GetWindowThreadProcessId(hwnd)[1]

        return psutil.Process(pid).name()

    except Exception:
        return None


def _bring_app_forward(
    app: str,
    task_id: str,
    sub_result: dict,
    ctx: dict,
    node_id: str = None,
    plan_id: str = None,
    round_number: int = None,
) -> None:
    """
    Best-effort focus_window through the same Safety gate and executor.
    Its action intent is linked to the same plan node.
    """
    try:
        decision = {
            "action": "focus_window",
            "params": {},
            "element": {},
            "observation_id": ctx.get("screenshot_id"),
        }

        req = _build_request(
            decision,
            app,
            task_id,
            node_id,
            plan_id,
            round_number,
        )

        verdict = normalize_decision(
            get_safety().check(req)
        )
        record_safety_decision(req, verdict)

        if verdict["decision"] != APPROVED:
            _record_action(
                sub_result,
                req,
                verdict,
                {},
            )
            return

        res = _act(req)

        _record_action(
            sub_result,
            req,
            verdict,
            {},
            res,
            ran=True,
        )

    except ActionPersistenceError:
     raise
    except Exception:
     pass


def _focus_before_first_look(
    app: str,
    task_id: str,
    sub_result: dict,
    node_id: str = None,
    plan_id: str = None,
    round_number: int = None,
) -> bool:
    """Focus the app before the first live look when necessary."""

    if not (
        HAS_ADAPTER
        and getattr(
            desktop_adapter,
            "live_requested",
            lambda: False,
        )()
    ):
        return False

    if getattr(
        desktop_adapter,
        "__name__",
        "",
    ).endswith("executor_bridge"):
        return False

    from vision.target_guard import (
        app_processes,
        _norm_proc,
    )

    procs = app_processes(app)

    if not procs:
        return False

    fg = foreground_process()

    if fg is None or _norm_proc(fg) in procs:
        return False

    if app_running(app) is not True:
        return False

    print(
        f"[worker] {fg} has the focus, not {app}: "
        f"focusing {app} before the first look"
    )

    sub_result.setdefault("prefocus", []).append(fg)

    _bring_app_forward(
        app,
        task_id,
        sub_result,
        {},
        node_id,
        plan_id,
        round_number,
    )

    return True


def _perform(
    decision: dict,
    app: str,
    task_id: str,
    safety,
    sub_result: dict,
    ctx: dict,
    label: str,
    node_id: str = None,
    plan_id: str = None,
    round_number: int = None,
):
    """
    SAFETY then ACT for one decided action.

    Returns (ok, exec_result).
    """
    element = decision.get("element") or {}

    live = (
        HAS_ADAPTER
        and getattr(
            desktop_adapter,
            "live_requested",
            lambda: False,
        )()
    )

    inside, why_not = check_target(
        decision.get("element"),
        ctx,
        app,
        live=live,
    )

    if not inside:
        sub_result["status"] = "needs_regrounding"
        sub_result["error"] = why_not
        sub_result["ungrounded_step"] = label

        if "belongs to another window" in (why_not or ""):
            _bring_app_forward(
                app,
                task_id,
                sub_result,
                ctx,
                node_id,
                plan_id,
                round_number,
            )
            sub_result["reground_code"] = "wrong_window"
        else:
            sub_result["reground_code"] = "off_window"

        return False, None

    req = _build_request(
        decision,
        app,
        task_id,
        node_id,
        plan_id,
        round_number,
    )

    verdict = normalize_decision(
        safety.check(req)
    )
    record_safety_decision(req, verdict)

    sub_result["last_safety_decision"] = verdict

    if verdict["decision"] == NEEDS_USER_APPROVAL:
        _record_action(
            sub_result,
            req,
            verdict,
            element,
        )

        sub_result["status"] = "needs_approval"
        sub_result["error"] = (
            f"approval needed: {verdict.get('reason')}"
        )
        sub_result["proposed_action"] = req

        return False, None

    if verdict["decision"] != APPROVED:
        _record_action(
            sub_result,
            req,
            verdict,
            element,
        )

        sub_result["status"] = "failed"
        sub_result["error"] = (
            f"safety {verdict['decision']}: "
            f"{verdict.get('reason')}"
        )

        if verdict.get("denied_by_user"):
            sub_result["denied_by_user"] = True

        return False, None

    approved_hash = verdict.get("proposal_hash")

    if (
        approved_hash
        and approved_hash != proposal_hash(req)
    ):
        _record_action(
            sub_result,
            req,
            verdict,
            element,
        )

        sub_result["status"] = "failed"
        sub_result["error"] = (
            "request changed after it was approved; not executed"
        )

        return False, None

    if live and decision.get("action") in KEYBOARD_ONLY:
        focused, why_not = _keyboard_focus_ok(
            app,
            task_id,
            sub_result,
            ctx,
            node_id,
            plan_id,
            round_number,
        )

        if not focused:
            _record_action(
                sub_result,
                req,
                verdict,
                element,
            )

            sub_result["status"] = "needs_regrounding"
            sub_result["error"] = why_not
            sub_result["reground_code"] = "wrong_window"

            return False, None

    exec_result = _act(req)

    sub_result["last_execution_result"] = exec_result

    _record_action(
        sub_result,
        req,
        verdict,
        element,
        exec_result,
        ran=True,
    )

    dry = bool(
        (exec_result.get("output") or {}).get("dry_run")
    )

    if dry:
        _note_dry_run()

    elif exec_result.get("status") in (
        "failed",
        "blocked",
        "cancelled",
    ):
        code = (
            (exec_result.get("output") or {}).get(
                "reject_code"
            )
        )

        sub_result["status"] = (
            "cancelled"
            if exec_result.get("status") == "cancelled"
            else (
                "needs_regrounding"
                if code in REGROUND_CODES
                else "failed"
            )
        )

        if sub_result["status"] == "needs_regrounding":
            sub_result["reground_code"] = code

            if code == "occluded":
                _bring_app_forward(
                    app,
                    task_id,
                    sub_result,
                    ctx,
                    node_id,
                    plan_id,
                    round_number,
                )

        sub_result["error"] = (
            f"execution {exec_result.get('status')}: "
            f"{exec_result.get('error')}"
        )

        return False, exec_result

    sub_result["steps_done"].append({
        "step": label,
        "status": (
            "dry_run"
            if dry
            else exec_result.get("status")
        ),
        "execution": {
            "action_type": req["action_type"],
            "duration_ms": exec_result.get("duration_ms"),
            "action_id": exec_result.get("action_id"),
        },
        "target": {
            "element_id": element.get("id"),
            "type": element.get("type"),
            "bbox_norm": element.get("bbox_norm"),
            "clickable": element.get("clickable"),
            "confidence": element.get("confidence"),
        },
        "decision": {
            "decider": decision["decider"],
            "why": decision["why"],
        },
        "safety": {
            "decision": verdict["decision"],
            "mock": verdict.get("mock"),
            "approval_scope": verdict.get("approval_scope"),
        },
        "quality": ctx["quality"]["score"],
    })

    if (
        not dry
        and exec_result.get("status") == "success"
    ):
        try:
            safety.forget(req)
        except Exception:
            pass

    return True, exec_result


def _keyboard_focus_ok(
    app: str,
    task_id: str,
    sub_result: dict,
    ctx: dict,
    node_id: str = None,
    plan_id: str = None,
    round_number: int = None,
):
    """Check keyboard focus before sending a key press."""

    from vision.target_guard import (
        app_processes,
        _norm_proc,
    )

    procs = app_processes(app)

    if not procs:
        return True, None

    fg = foreground_process()

    if fg is None or _norm_proc(fg) in procs:
        return True, None

    _bring_app_forward(
        app,
        task_id,
        sub_result,
        ctx,
        node_id,
        plan_id,
        round_number,
    )

    fg2 = foreground_process()

    if fg2 is None or _norm_proc(fg2) in procs:
        return True, None

    return (
        False,
        f"keyboard focus is on {fg2!r}, not {app!r}: "
        "key press not sent",
    )


def _relook(sub_result: dict, relooks: int) -> bool:
    """Retry only bounded executor refusals that require a fresh look."""

    code = sub_result.pop("reground_code", None)

    if not code:
        return False

    if relooks >= reground_retries():
        sub_result["error"] = (
            f"{sub_result.get('error')} "
            f"(looked again {relooks} time(s); still {code})"
        )
        return False

    sub_result.setdefault("relooks", []).append(code)
    sub_result["status"] = "running"

    sub_result.pop("error", None)

    print(
        f"[worker] {code}: looking at the screen again "
        f"({relooks + 1}/{reground_retries()})"
    )

    return True


def _observe(sub_result: dict, ctx: dict) -> bool:
    """Record what we see. False means the screen is not readable enough."""

    sub_result["last_vision_result"] = ctx
    sub_result.setdefault("looks", []).append(
        look_summary(ctx)
    )
    sub_result["vision_source"] = ctx["vision_source"]
    sub_result["quality"] = ctx["quality"]

    if ctx["needs_review"]:
        sub_result["status"] = "needs_review"
        sub_result["error"] = (
            f"vision_not_actionable: "
            f"{ctx['quality']['reasons']}"
        )
        return False

    return True


def _capture(
    task_id,
    node,
    app,
    ctx,
    decision=None,
    decide_seconds=None,
    note=None,
):
    """Save test capture data when NELLY_TEST_CAPTURE_DIR is enabled."""

    try:
        from gateway.test_capture import save_look
    except Exception:
        return

    save_look(
        task_id,
        node,
        app,
        ctx,
        decision,
        decide_seconds,
        note,
    )


def _checked_reason(why: str) -> str:
    """Keep checked facts out of model history; replace unchecked claims."""

    why = str(why or "")

    if why.startswith("model says not doable here"):
        return (
            "no action was chosen last time "
            "(that answer was not checked, do not rely on it)."
        )

    return f"that did not work ({why[:200]})."


def _screen_sig(ctx: dict) -> frozenset:
    """Reduce a look to window identity and visible element types/text."""

    window = (
        ctx.get("window")
        if isinstance(ctx.get("window"), dict)
        else {}
    )

    items = {
        (
            "window",
            str(window.get("process") or ""),
            str(ctx.get("window_title") or ""),
        )
    }

    for element in (
        ctx.get("all_elements")
        or ctx.get("elements")
        or []
    ):
        items.add((
            str(element.get("type") or ""),
            str(element.get("text") or "").strip().lower(),
        ))

    return frozenset(items)


def screen_change(
    before: frozenset,
    after: frozenset,
) -> str:
    """Estimate visible screen change between two looks."""

    if before is None:
        return "no action yet"

    union = before | after

    same = (
        len(before & after) / len(union)
        if union else 1.0
    )

    if same >= 0.95:
        return (
            "no (the screen looks the same: "
            "the last action had no visible effect)"
        )

    if same >= 0.8:
        return "a little"

    return "yes"


def _wait(seconds: int) -> bool:
    """Wait in small slices so cancellation remains responsive."""

    end = time.time() + seconds

    while time.time() < end:
        if control.cancelled():
            return False

        time.sleep(
            min(0.2, max(0.0, end - time.time()))
        )

    return True


def _sig(decision: dict) -> tuple:
    params = decision["params"]

    return (
        decision["action"],
        (decision.get("element") or {}).get("id"),
        params.get("text"),
        tuple(params.get("keys") or ()),
        params.get("path"),
    )


def _run_loop(
    app,
    node,
    hints,
    task_id,
    screenshot,
    scenario,
    flag,
    max_actions,
    node_id=None,
    plan_id=None,
    round_number=None,
) -> dict:
    """
    Worker loop: look -> decide -> safety -> act -> look again.

    Every executed action, including focus and chained actions,
    receives the originating plan-node metadata.
    """

    sub_result = {
        "app": app,
        "node": node,
        "node_id": node_id,
        "plan_id": plan_id,
        "round": round_number,
        "status": "running",
        "steps_done": [],
        "mode": "loop",
    }

    safety = get_safety()

    history = []
    sigs = []
    shot = screenshot

    finds = 0
    acted_on = None

    _focus_before_first_look(
        app,
        task_id,
        sub_result,
        node_id,
        plan_id,
        round_number,
    )

    for _ in range(max_actions):
        relooks = 0

        while True:
            if control.cancelled():
                sub_result["status"] = "cancelled"
                sub_result["error"] = "cancelled by the user"
                return sub_result

            ctx = perceive_screen(
                app,
                node,
                shot,
                scenario,
            )

            if not _observe(sub_result, ctx):
                return sub_result

            other = foreign_window(app, ctx)

            if other and app_running(app) is not False:
                if relooks < reground_retries():
                    relooks += 1

                    sub_result.setdefault(
                        "relooks", []
                    ).append("wrong_window")

                    print(
                        f"[worker] {other} is in front, not {app}: "
                        f"focusing {app} and looking again "
                        f"({relooks}/{reground_retries()})"
                    )

                    _capture(
                        task_id,
                        node,
                        app,
                        ctx,
                        note=f"{other} in front: refocus",
                    )

                    _bring_app_forward(
                        app,
                        task_id,
                        sub_result,
                        ctx,
                        node_id,
                        plan_id,
                        round_number,
                    )

                    shot = screenshot
                    continue

                sub_result["status"] = "needs_regrounding"
                sub_result["error"] = (
                    f"target_outside_window: the screen was read "
                    f"from {other!r}, not {app!r} "
                    f"(looked again {relooks} time(s))"
                )
                sub_result["ungrounded_step"] = node

                return sub_result

            seen_now = _screen_sig(ctx)
            t_decide = time.time()

            decision = decide_next(
                app,
                node,
                flag,
                hints,
                history,
                ctx,
                screen_changed=screen_change(
                    acted_on,
                    seen_now,
                ),
            )

            decision["observation_id"] = ctx.get(
                "screenshot_id"
            )

            _capture(
                task_id,
                node,
                app,
                ctx,
                decision,
                round(time.time() - t_decide, 1),
            )

            if decision["status"] != "ok":
                model_error = str(
                    decision.get("why", "")
                ).startswith("decider_error:")

                if finds < find_retries() and not model_error:
                    finds += 1

                    history.append(
                        f"(attempt {finds}: "
                        f"{_checked_reason(decision['why'])} "
                        "Look at the screen again and find another "
                        "way to reach the goal, for example a "
                        "keyboard shortcut, open_app or focus_window.)"
                    )

                    sub_result.setdefault(
                        "find_attempts", []
                    ).append(
                        str(decision["why"])[:200]
                    )

                    print(
                        f"[worker] could not find the target "
                        f"({finds}/{find_retries()}): looking again"
                    )

                    shot = screenshot
                    continue

                sub_result["status"] = "needs_regrounding"
                sub_result["error"] = (
                    f"step_not_resolved: {node!r} "
                    f"({decision['why']})"
                    + (
                        f" (searched {finds} more time(s))"
                        if finds else ""
                    )
                )
                sub_result["ungrounded_step"] = node

                return sub_result

            if decision["action"] == "finish":
                sub_result["status"] = "completed"
                sub_result["finish_reason"] = decision["why"]
                return sub_result

            if decision["action"] == "ask_user":
                question = decision["params"]["question"]

                sub_result["status"] = "needs_input"
                sub_result["question"] = question
                sub_result["error"] = (
                    f"need your input: {question}"
                )

                return sub_result

            sigs.append(_sig(decision))

            if (
                len(sigs) >= STUCK_AFTER
                and len(set(sigs[-STUCK_AFTER:])) == 1
            ):
                sub_result["status"] = "failed"
                sub_result["error"] = (
                    f"stuck: repeated {decision['action']} "
                    f"{STUCK_AFTER} times with no progress"
                )
                return sub_result

            if decision["action"] == "wait":
                seconds = decision["params"]["seconds"]

                print(
                    f"[worker] waiting {seconds} s for {app}"
                )

                sub_result.setdefault(
                    "waits", []
                ).append(seconds)

                if not _wait(seconds):
                    sub_result["status"] = "cancelled"
                    sub_result["error"] = "cancelled by the user"
                    return sub_result

                ok, exec_result = True, None
                break

            ok, exec_result = _perform(
                decision,
                app,
                task_id,
                safety,
                sub_result,
                ctx,
                f"{decision['action']}: {decision['why']}",
                node_id,
                plan_id,
                round_number,
            )

            if ok:
                for i, step in enumerate(
                    decision.get("then") or []
                ):
                    if control.cancelled():
                        sub_result["status"] = "cancelled"
                        sub_result["error"] = (
                            "cancelled by the user"
                        )
                        return sub_result

                    follow = {
                        "status": "ok",
                        "action": "press",
                        "element": None,
                        "params": dict(step),
                        "why": (
                            f"then after {decision['action']}"
                        ),
                        "decider": decision["decider"],
                        "observation_id": decision.get(
                            "observation_id"
                        ),
                    }

                    ok2, exec2 = _perform(
                        follow,
                        app,
                        task_id,
                        safety,
                        sub_result,
                        ctx,
                        (
                            f"press {'+'.join(step['keys'])}: "
                            f"then #{i + 1}"
                        ),
                        node_id,
                        plan_id,
                        round_number,
                    )

                    if not ok2:
                        return sub_result

                    exec_result = exec2

                    decision["why"] += (
                        f"; then pressed "
                        f"{'+'.join(step['keys'])}"
                    )

                break

            if _relook(sub_result, relooks):
                relooks += 1
                sigs.pop()
                shot = screenshot
                continue

            return sub_result

        acted_on = seen_now

        history.append(
            f"{len(history) + 1}. {decision['action']} "
            f"{(decision.get('element') or {}).get('id') or ''} "
            f"{decision['why']}".strip()
        )

        shot = (
            (exec_result or {}).get("screenshot_after_ref")
            or screenshot
        )

    sub_result["status"] = "failed"
    sub_result["error"] = (
        f"max_actions_exhausted: {max_actions} actions "
        "and the sub-goal is not finished"
    )

    return sub_result


def _run_steps(
    app,
    node,
    steps,
    task_id,
    screenshot,
    scenario,
    flag,
    node_id=None,
    plan_id=None,
    round_number=None,
) -> dict:
    """Legacy one-action-per-step mode with the same node metadata."""

    sub_result = {
        "app": app,
        "node": node,
        "node_id": node_id,
        "plan_id": plan_id,
        "round": round_number,
        "status": "running",
        "steps_done": [],
        "mode": "steps",
    }

    safety = get_safety()

    for step in steps:
        relooks = 0

        while True:
            if control.cancelled():
                sub_result["status"] = "cancelled"
                sub_result["error"] = "cancelled by the user"
                return sub_result

            ctx = perceive_screen(
                app,
                step,
                screenshot,
                scenario,
            )

            if not _observe(sub_result, ctx):
                return sub_result

            decision = decide_action(
                step,
                app,
                node,
                ctx,
                flag=flag,
            )

            decision["observation_id"] = ctx.get(
                "screenshot_id"
            )

            if decision["status"] != "ok":
                sub_result["status"] = "needs_regrounding"
                sub_result["error"] = (
                    f"step_not_resolved: {step!r} "
                    f"({decision['why']})"
                )
                sub_result["ungrounded_step"] = step

                return sub_result

            ok, _ = _perform(
                decision,
                app,
                task_id,
                safety,
                sub_result,
                ctx,
                step,
                node_id,
                plan_id,
                round_number,
            )

            if ok:
                break

            if _relook(sub_result, relooks):
                relooks += 1
                continue

            return sub_result

    sub_result["status"] = "completed"

    return sub_result


def run_app_subgraph(
    app: str,
    node: str,
    steps: list,
    task_id: str,
    screenshot=None,
    scenario: str = None,
    flag: str = None,
    max_actions: int = None,
    node_id: str = None,
    plan_id: str = None,
    round_number: int = None,
) -> dict:
    """
    Run the app worker.

    node_id, plan_id and round_number are optional to preserve
    compatibility with existing direct callers and tests.
    """

    if isinstance(steps, str):
        steps = [steps]

    use_loop = (
        llm.available()
        and os.getenv(
            "NELLY_ACTION_DECIDER", ""
        ).lower() != "legacy"
    )

    if use_loop:
        res = _run_loop(
            app,
            node,
            steps,
            task_id,
            screenshot,
            scenario,
            flag,
            max_actions or MAX_ACTIONS,
            node_id,
            plan_id,
            round_number,
        )

    else:
        res = _run_steps(
            app,
            node,
            steps,
            task_id,
            screenshot,
            scenario,
            flag,
            node_id,
            plan_id,
            round_number,
        )

    if res.get("status") not in ("completed", "dry_run"):
        print(
            f"[worker] {app}: stopped with status "
            f"{res.get('status')}: "
            f"{str(res.get('error') or 'no error text')[:240]}"
        )

    return res
