"""
Generic App Sub-Graph — Hamlet Worker
Reusable for any app. Delegated by Main.
Calls the vision package through vision.vision_adapter when it is installed; otherwise a loudly labelled
FAKE screen. Both go through vision.adapter so the worker sees ONE shape (the vision package's ScreenObservation 0.3).
"""
from typing import TypedDict, Optional
import os
import time
import uuid

try:
    from execution import desktop_adapter
    HAS_ADAPTER = True
except Exception:                                   # execution module not present yet
    desktop_adapter = None
    HAS_ADAPTER = False

from vision.adapter import normalize, fake_observation, failed_context
from gateway.trace import look_summary
from vision.target_guard import check_target
from vision.validate import validate_observation
from vision import vision_adapter
import os
import time
import llm
from graph import control
from graph.action_decider import decide_action, decide_next, foreign_window, app_running
from graph.safety_port import (get_safety, classify, destructive_reason, proposal_hash, normalize_decision,
                               APPROVED, NEEDS_USER_APPROVAL)

# Opt-in: NELLY_EXECUTOR=desktop runs the desktop executor through execution/executor_bridge.py (same execute() and
# live_requested() as desktop_adapter). Default: our interim executor, execution/desktop_adapter.py; the default
# never imports execution.desktop or the bridge. Without the vision package, require() stops with a clear message.
if HAS_ADAPTER and os.getenv("NELLY_EXECUTOR", "").strip().lower() in ("desktop", "team1"):   # "team1" = old name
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


# ---- Vision (nelly_vision) ----
def perceive_screen(app: str, target: str, screenshot=None, scenario: str = None) -> dict:
    """
    Unified entry -> normalized screen context (quality gated).
    * vision installed  -> real observation; a crash becomes needs_review (never a silent fake screen)
    * not installed     -> FAKE screen, labelled fake in detector + warnings (dry runs / tests only)
    """
    if not vision_adapter.available():
        ctx = normalize(fake_observation(app, target), source="fake", target=target)
        # A fake screen may only feed a DRY run. With a real input backend it must stop, never click fake coordinates.
        live = HAS_ADAPTER and desktop_adapter.live_requested() \
            and os.getenv("NELLY_ALLOW_FAKE_VISION", "") != "1"
        ctx["needs_review"] = live
        if live:
            ctx["warnings"].append("fake vision with a live executor: refusing to act (unset NELLY_LIVE_INPUT)")
        return ctx
    # F5: a live run always looks at the LIVE screen. A screenshot file has no window or monitor, so the vision package's
    # window / DPI checks cannot run on it; files are for dry runs, tests and replays only.
    ignored = None
    if screenshot is not None and HAS_ADAPTER and getattr(desktop_adapter, "live_requested", lambda: False)():
        ignored, screenshot = screenshot, None
    t_look = time.time()
    try:
        raw = vision_adapter.observe(screenshot=screenshot, target=target)   # NELLY_VISION_TIMEOUT applies
    except Exception as e:                                   # noqa: BLE001
        print(f"[Vision] failed: {type(e).__name__}: {e}")
        return failed_context(f"vision_error:{type(e).__name__}: {e}")
    ok, errs = validate_observation(raw)
    ctx = normalize(raw, source="nelly_vision", target=target)
    ctx["look_seconds"] = round(time.time() - t_look, 1)
    if ignored is not None:
        ctx["warnings"].append(f"live run: screenshot file ignored ({os.path.basename(str(ignored))}), "
                               "live screen captured instead")
    # F3: the vision package's GroundingResult for this target (the decider prefers it to our own word matching)
    ctx["grounding"] = getattr(vision_adapter, "last_grounding", lambda: None)()
    if not ok:
        print(f"[Vision] contract violation: {errs[:3]}")
        ctx["warnings"].append(f"contract_violation:{errs[:2]}")
        ctx["needs_review"] = True
    return ctx


_dry_noted = [False]


def _note_dry_run():
    """Say it once, loudly: nothing is being clicked in this run."""
    if _dry_noted[0]:
        return
    _dry_noted[0] = True
    print("[execution] DRY RUN — nothing is clicked or typed (set NELLY_LIVE_INPUT=1 to act for real).")
    print("            Steps are recorded as 'dry_run', never as 'success'.")


def _build_request(decision: dict, app: str, task_id: str, *, session_id: str = "", task_goal: str = "",
                   ctx: dict | None = None) -> dict:
    """The ONE frozen ExecutionRequest. Safety sees exactly this; the executor runs exactly this."""
    element = decision.get("element") or {}
    risk, reversible = classify(decision["action"])      # static table; the real Safety may override
    destructive = destructive_reason(decision["action"], decision.get("params"),
                                     f"{element.get('text') or ''} {element.get('description') or ''}", app=app)
    # Delete is ordinary text editing only after the restricted Notepad gate proves the
    # exact authorized document window. It remains blocked in dialogs and all other apps.
    if (os.getenv("NELLY_MOCK_LIVE_PROFILE", "").strip().lower() == "restricted_mock_live" and
            app.strip().lower() == "notepad" and decision.get("action") == "press" and
            any(str(k).lower() == "delete" for k in (decision.get("params") or {}).get("keys", []))):
        destructive = ""
    req = {
        "action_id": str(uuid.uuid4()),
        "task_id": task_id,
        "session_id": session_id,
        "task_goal": task_goal,
        "risk_level": risk,
        "reversible": reversible,
        "action_type": decision["action"],
        "target_element_id": element.get("id"),
        "target_stable_id": element.get("stable_id") or None,  # same physical control across looks: Safety's retry key
        "parameters": decision["params"],
        "application": app,
        "strategy": "vision_fallback",
        "observation_id": decision.get("observation_id"),
    }
    ctx = ctx if isinstance(ctx, dict) else {}
    obs = ctx.get("observation") if isinstance(ctx.get("observation"), dict) else {}
    window = obs.get("window") if isinstance(obs.get("window"), dict) else ctx.get("window")
    if isinstance(window, dict):
        req["execution_context"] = {"window": dict(window), "target_element": dict(element)}
    if destructive:                                       # Safety asks every time, in every mode
        req["destructive"] = destructive
    return req


def _act(req: dict) -> dict:
    """
    Run an already-approved ExecutionRequest.

    No adapter present -> return a neutral record. It is NOT "success": the step is
    reported as unexecuted so nobody downstream can mistake intention for action.
    """
    if not HAS_ADAPTER:
        return {"action_id": req["action_id"], "task_id": req["task_id"], "status": "unexecuted",
                "verification_status": "not_verified", "strategy_used": "none",
                "duration_ms": 0, "output": {"action_type": req["action_type"]},
                "error": "no execution adapter installed", "screenshot_after_ref": None}
    res = desktop_adapter.execute(req)
    res.setdefault("output", {})["action_type"] = req["action_type"]
    return res


# Refusals that mean "the picture no longer matches the screen": the worker reports needs_regrounding (Verify then
# escalates to the user) instead of failed. wrong_window: the desktop executor's focus guard (another window is in front).
# occluded: something covers the target point at click time (often the terminal that just asked for approval);
# bringing the app forward and looking again clears it in the common case, instead of failing the sub-goal at once.
REGROUND_CODES = ("stale", "window_moved", "window_resized", "window_gone", "window_minimized", "off_window",
                  "stale_target", "wrong_window", "occluded")


def reground_retries() -> int:
    """F4: how many times the worker looks again after a REGROUND_CODES refusal before escalating (default 2)."""
    try:
        return max(0, int(os.getenv("NELLY_REGROUND_RETRIES", "2")))
    except ValueError:
        return 2


def find_retries() -> int:
    """How many extra looks the worker may spend when it cannot find the target (default 3, 0 = stop at once,
    at most 10). Bounded on purpose: an endless search burns minutes of model and vision time."""
    try:
        return min(10, max(0, int(os.getenv("NELLY_FIND_RETRIES", "3"))))
    except ValueError:
        return 3


def _relook(sub_result: dict, relooks: int) -> bool:
    """After a failed _perform: True = look again (a fresh capture and decision), False = stop. Only executor
    refusals in REGROUND_CODES are retried, never Safety decisions or other errors; the count is bounded."""
    code = sub_result.pop("reground_code", None)
    if not code:
        return False
    if relooks >= reground_retries():
        sub_result["error"] = f"{sub_result.get('error')} (looked again {relooks} time(s); still {code})"
        return False
    sub_result.setdefault("relooks", []).append(code)
    sub_result["status"] = "running"
    sub_result.pop("error", None)
    print(f"[worker] {code}: looking at the screen again ({relooks + 1}/{reground_retries()})")
    return True
MAX_ACTIONS = int(os.getenv("NELLY_MAX_ACTIONS", "8"))     # the worker's leash per sub-goal
STUCK_AFTER = 3                                             # same action this many times in a row = stuck


def _record_action(sub_result: dict, req: dict, verdict: dict, element: dict,
                   exec_result: dict = None, ran: bool = False):
    """One row per proposed action (the action level; the node level is the plan node itself)."""
    sub_result.setdefault("actions", []).append({
        "action_id": req["action_id"], "task_id": req["task_id"],
        "action_type": req["action_type"], "element_id": element.get("id"),
        "risk_level": verdict.get("risk_level") or req.get("risk_level"),
        "decision": verdict.get("decision"), "reason": verdict.get("reason"),
        "policy_id": verdict.get("policy_id"), "policy_mode": verdict.get("policy_mode"),
        "approval_id": verdict.get("approval_id"), "approval_scope": verdict.get("approval_scope"),
        "proposal_hash": verdict.get("proposal_hash"), "mock": verdict.get("mock"),
        "result_status": (exec_result or {}).get("status") if ran else "not_run",
        "screenshot_ref": (exec_result or {}).get("screenshot_after_ref") if ran else None,
        "latency_ms": (exec_result or {}).get("duration_ms") if ran else None,
        "reject_code": ((exec_result or {}).get("output") or {}).get("reject_code") if ran else None,
        # key names only (never typed text): which shortcut ran is needed to read a trace
        "keys": list((req.get("parameters") or {}).get("keys") or []) or None,
    })


KEYBOARD_ONLY = ("press",)          # actions that go to the focused window without a click that would focus it


def foreground_process():
    """Process name of the window that has the keyboard focus (Windows); None when unknown."""
    try:
        import psutil
        import win32gui
        import win32process
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        return psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1]).name()
    except Exception:                                        # noqa: BLE001  (not Windows, or no access)
        return None


def _keyboard_focus_ok(app: str, task_id: str, sub_result: dict, ctx: dict):
    """Before a key press: the app must have the keyboard focus, or the keys land in another window (the capture
    can show the app's window while a terminal is in front). One focus_window try, then (ok, why)."""
    from vision.target_guard import app_processes, _norm_proc      # noqa: PLC0415
    procs = app_processes(app)
    if not procs:
        return True, None
    fg = foreground_process()
    if fg is None or _norm_proc(fg) in procs:
        return True, None
    _bring_app_forward(app, task_id, sub_result, ctx)
    fg2 = foreground_process()
    if fg2 is None or _norm_proc(fg2) in procs:
        return True, None
    return False, f"keyboard focus is on {fg2!r}, not {app!r}: key press not sent"


def _bring_app_forward(app: str, task_id: str, sub_result: dict, ctx: dict, session_id: str = "", task_goal: str = "") -> None:
    """Best effort focus_window for the step's app, through the same Safety gate and executor as any action.
    It never raises and never clicks; if it is not approved or not executed, the next look simply fails again."""
    try:
        decision = {"action": "focus_window", "params": {}, "element": {}, "observation_id": ctx.get("screenshot_id")}
        req = _build_request(decision, app, task_id, session_id=session_id, task_goal=task_goal, ctx=ctx)
        verdict = normalize_decision(get_safety().check(req))
        if verdict["decision"] != APPROVED:
            return
        res = _act(req)
        _record_action(sub_result, req, verdict, {}, res, ran=True)
    except Exception:                                        # noqa: BLE001
        pass


def _focus_before_first_look(app: str, task_id: str, sub_result: dict) -> bool:
    """Live runs: when another program has the focus (NELLY is usually started from a terminal or VS Code) and the
    app is running, bring the app forward BEFORE the first look. Asking Windows which window is in front takes
    milliseconds; finding it out from a look cost one whole look (30-65 s in every test session).
    Best effort, through the same Safety gate and executor as any action (_bring_app_forward). If it does not work,
    the check after the look still refocuses, as before. True when a focus was requested."""
    if not (HAS_ADAPTER and getattr(desktop_adapter, "live_requested", lambda: False)()):
        return False                                     # dry runs and tests: nothing is focused
    if getattr(desktop_adapter, "__name__", "").endswith("executor_bridge"):
        return False                                     # that executor binds every action to a look: none exists yet
    from vision.target_guard import app_processes, _norm_proc      # noqa: PLC0415
    procs = app_processes(app)
    if not procs:
        return False                                     # unknown app: no process name to compare with
    fg = foreground_process()
    if fg is None or _norm_proc(fg) in procs:
        return False
    if app_running(app) is not True:
        return False                                     # not running: opening it is the decider's job (open_app)
    print(f"[worker] {fg} has the focus, not {app}: focusing {app} before the first look")
    sub_result.setdefault("prefocus", []).append(fg)
    _bring_app_forward(app, task_id, sub_result, {})
    return True


def _perform(decision: dict, app: str, task_id: str, safety, sub_result: dict, ctx: dict, label: str,
             session_id: str = "", task_goal: str = ""):
    """
    SAFETY then ACT for one decided action, and record it.
    Returns (ok, exec_result). ok=False means the worker must stop: sub_result already says why.
    """
    element = decision.get("element") or {}
    # F1: a pointer target must lie inside the named app's window, or the request is never built or sent.
    live = HAS_ADAPTER and getattr(desktop_adapter, "live_requested", lambda: False)()
    inside, why_not = check_target(decision.get("element"), ctx, app, live=live)
    if not inside:
        sub_result["status"] = "needs_regrounding"
        sub_result["error"] = why_not
        sub_result["ungrounded_step"] = label
        if "belongs to another window" in (why_not or ""):
            # Another window was in front when the screen was read: ask for the app's window (Safety decides),
            # then let the loop look again, bounded by NELLY_REGROUND_RETRIES. No click is sent to the wrong window.
            _bring_app_forward(app, task_id, sub_result, ctx)
            sub_result["reground_code"] = "wrong_window"
        else:
            # The element lies outside the app's window (taskbar, another monitor area): look again and let the
            # decider choose an element inside the window (bounded by NELLY_REGROUND_RETRIES), instead of
            # stopping at once (the old behaviour: needs_regrounding with no reground_code, so no retry).
            sub_result["reground_code"] = "off_window"
        return False, None
    req = _build_request(decision, app, task_id, session_id=session_id, task_goal=task_goal, ctx=ctx)

    verdict = normalize_decision(safety.check(req))      # whatever it returns, only the frozen words count
    sub_result["last_safety_decision"] = verdict
    if verdict["decision"] == NEEDS_USER_APPROVAL:
        _record_action(sub_result, req, verdict, element)
        sub_result["status"] = "needs_approval"
        sub_result["error"] = f"approval needed: {verdict.get('reason')}"
        sub_result["proposed_action"] = req              # frozen: what the user would approve
        return False, None
    if verdict["decision"] != APPROVED:
        _record_action(sub_result, req, verdict, element)
        sub_result["status"] = "failed"
        sub_result["error"] = f"safety {verdict['decision']}: {verdict.get('reason')}"
        return False, None

    # what runs must be exactly what was approved
    approved_hash = verdict.get("proposal_hash")
    if approved_hash and approved_hash != proposal_hash(req):
        _record_action(sub_result, req, verdict, element)
        sub_result["status"] = "failed"
        sub_result["error"] = "request changed after it was approved; not executed"
        return False, None

    # Keyboard focus is checked LAST, right before the key goes out: answering an approval (y/n) in the terminal
    # moves the focus to the terminal, and a key pressed then would land in NELLY's own prompt.
    if live and decision.get("action") in KEYBOARD_ONLY:
        focused, why_not = _keyboard_focus_ok(app, task_id, sub_result, ctx)
        if not focused:
            _record_action(sub_result, req, verdict, element)
            sub_result["status"] = "needs_regrounding"
            sub_result["error"] = why_not
            sub_result["reground_code"] = "wrong_window"         # the loop may look again (bounded)
            return False, None
    exec_result = _act(req)
    sub_result["last_execution_result"] = exec_result
    _record_action(sub_result, req, verdict, element, exec_result, ran=True)
    dry = bool((exec_result.get("output") or {}).get("dry_run"))
    if dry:
        _note_dry_run()
    elif exec_result.get("status") in ("failed", "blocked", "cancelled"):
        code = (exec_result.get("output") or {}).get("reject_code")
        # The vision package refused the click because the picture is out of date: look again, do not call it a failure
        sub_result["status"] = ("cancelled" if exec_result.get("status") == "cancelled"
                                else "needs_regrounding" if code in REGROUND_CODES else "failed")
        if sub_result["status"] == "needs_regrounding":
            sub_result["reground_code"] = code           # F4: the loop may look again (bounded)
            if code == "occluded":
                # Something covers the target point (often the terminal that just asked for approval):
                # raise the app's own window first, then the fresh look sees whether the point is clear.
                _bring_app_forward(app, task_id, sub_result, ctx)
        sub_result["error"] = f"execution {exec_result.get('status')}: {exec_result.get('error')}"
        return False, exec_result

    sub_result["steps_done"].append({
        "step": label,
        "status": "dry_run" if dry else exec_result.get("status"),
        "execution": {"action_type": req["action_type"],
                      "duration_ms": exec_result.get("duration_ms"),
                      "action_id": exec_result.get("action_id")},
        "target": {"element_id": element.get("id"), "type": element.get("type"),
                   "bbox_norm": element.get("bbox_norm"),            # The vision package: [x1, y1, x2, y2], 0..1
                   "clickable": element.get("clickable"),
                   "confidence": element.get("confidence")},
                   "decision": {"decider": decision["decider"], "why": decision["why"]},
                   "safety": {"decision": verdict["decision"], "mock": verdict.get("mock"),
                              "approval_scope": verdict.get("approval_scope")},
                   "quality": ctx["quality"]["score"],
    })
    if not dry and exec_result.get("status") == "success":
        try:
            safety.forget(req)             # the 'once' approval is spent: an identical later action asks again
        except Exception:                                       # noqa: BLE001
            pass
    return True, exec_result


def _observe(sub_result: dict, ctx: dict) -> bool:
    """Record what we see. False = the screen is not readable enough to act on."""
    sub_result["last_vision_result"] = ctx
    sub_result.setdefault("looks", []).append(look_summary(ctx))     # kept for the run viewer / trace
    sub_result["vision_source"] = ctx["vision_source"]
    sub_result["quality"] = ctx["quality"]
    if ctx["needs_review"]:      # don't act on unreadable grounding — escalate instead of guessing
        sub_result["status"] = "needs_review"
        sub_result["error"] = f"vision_not_actionable: {ctx['quality']['reasons']}"
        return False
    return True


def _capture(task_id, node, app, ctx, decision=None, decide_seconds=None, note=None):
    """NELLY_TEST_CAPTURE_DIR: keep this look for later study (gateway/test_capture.py). Never stops the run."""
    try:
        from gateway.test_capture import save_look                     # noqa: PLC0415
    except Exception:                                                  # noqa: BLE001  (module not present)
        return
    save_look(task_id, node, app, ctx, decision, decide_seconds, note)


def _checked_reason(why: str) -> str:
    """What may go back into the model's history after an unresolved decision. Reasons this code checked itself
    (an element id that is not on screen, an unusable element, a refused key combination...) are kept; the
    model's own free-text claim ("model says not doable here: ...") is replaced by a neutral note."""
    why = str(why or "")
    if why.startswith("model says not doable here"):
        return "no action was chosen last time (that answer was not checked, do not rely on it)."
    return f"that did not work ({why[:200]})."


def _screen_sig(ctx: dict) -> frozenset:
    """What a look saw, reduced to a set: window process and title, and (type, text) of every element."""
    window = ctx.get("window") if isinstance(ctx.get("window"), dict) else {}
    items = {("window", str(window.get("process") or ""), str(ctx.get("window_title") or ""))}
    for e in ctx.get("all_elements") or ctx.get("elements") or []:
        items.add((str(e.get("type") or ""), str(e.get("text") or "").strip().lower()))
    return frozenset(items)


def screen_change(before: frozenset, after: frozenset) -> str:
    """How much the screen changed between the look an action was decided on and the look after it.
    OCR text wobbles a little between looks, so a near-identical set counts as unchanged."""
    if before is None:
        return "no action yet"
    union = before | after
    same = len(before & after) / len(union) if union else 1.0
    if same >= 0.95:
        return "no (the screen looks the same: the last action had no visible effect)"
    if same >= 0.8:
        return "a little"
    return "yes"


def _wait(seconds: int) -> bool:
    """Sleep in small slices so Ctrl+C / the corner stop still works. False = cancelled while waiting."""
    end = time.time() + seconds
    while time.time() < end:
        if control.cancelled():
            return False
        time.sleep(min(0.2, max(0.0, end - time.time())))
    return True


def _sig(decision: dict) -> tuple:
    p = decision["params"]
    return (decision["action"], (decision.get("element") or {}).get("id"),
            p.get("text"), tuple(p.get("keys") or ()), p.get("path"))


def _run_loop(app, node, hints, task_id, screenshot, scenario, flag, max_actions,
              session_id="", task_goal="") -> dict:
    """
    The worker as a mini-agent: look -> decide ONE action -> safety -> act -> look again,
    until the model says `finish`, the leash runs out, or it gets stuck.
    It never judges success: `finish` only means "I think I am done"; Verify decides.
    A refusal because the screen changed (REGROUND_CODES) is followed by a fresh look, at most
    reground_retries() times per action (F4); those re-looks do not use up the action leash.
    """
    sub_result = {"app": app, "node": node, "status": "running", "steps_done": [], "mode": "loop"}
    safety = get_safety()
    history, sigs, shot = [], [], screenshot
    finds = 0                                                # looks that found no usable target (whole sub-goal)
    acted_on = None                                          # what the screen was when the last action was decided
    _focus_before_first_look(app, task_id, sub_result)

    for _ in range(max_actions):
        relooks = 0
        while True:
            if control.cancelled():
                sub_result["status"] = "cancelled"
                sub_result["error"] = "cancelled by the user"
                return sub_result
            ctx = perceive_screen(app, node, shot, scenario)
            if not _observe(sub_result, ctx):
                return sub_result
            other = foreign_window(app, ctx)
            if other and app_running(app) is not False:
                # Another program is in front and the app is running: bring the app forward and look again
                # (bounded, no action used up). The other window's contents never reach the model.
                if relooks < reground_retries():
                    relooks += 1
                    sub_result.setdefault("relooks", []).append("wrong_window")
                    print(f"[worker] {other} is in front, not {app}: focusing {app} and looking again "
                          f"({relooks}/{reground_retries()})")
                    _capture(task_id, node, app, ctx, note=f"{other} in front: refocus")
                    _bring_app_forward(app, task_id, sub_result, ctx)
                    shot = screenshot
                    continue
                sub_result["status"] = "needs_regrounding"
                sub_result["error"] = (f"target_outside_window: the screen was read from {other!r}, not {app!r} "
                                       f"(looked again {relooks} time(s))")
                sub_result["ungrounded_step"] = node
                return sub_result

            seen_now = _screen_sig(ctx)
            t_decide = time.time()
            decision = decide_next(app, node, flag, hints, history, ctx,
                                   screen_changed=screen_change(acted_on, seen_now))
            decision["observation_id"] = ctx.get("screenshot_id")
            _capture(task_id, node, app, ctx, decision, round(time.time() - t_decide, 1))
            if decision.get("status") in {"provider_failure", "worker_failure"}:
                sub_result["status"] = "provider_failed"
                sub_result["error"] = decision.get("why", "LLM provider failed")
                sub_result["provider_failure"] = decision.get("failure") or {}
                sub_result["retryable"] = not bool(sub_result.get("actions"))
                return sub_result
            if decision["status"] != "ok":
                # Keep searching (bounded): tell the model what did not work, look again, let it try another way.
                model_error = str(decision.get("why", "")).startswith("decider_error:")
                if finds < find_retries() and not model_error:   # a model / provider error is not a vision problem
                    finds += 1
                    # The model's own excuse is NOT fed back: a wrong reason (or one copied from screen text)
                    # would be repeated as a fact on every later look. Only checked facts go back.
                    history.append(f"(attempt {finds}: {_checked_reason(decision['why'])} Look at the screen "
                                   f"again and find another way to reach the goal, for example a keyboard "
                                   f"shortcut, open_app or focus_window.)")
                    sub_result.setdefault("find_attempts", []).append(str(decision["why"])[:200])
                    print(f"[worker] could not find the target ({finds}/{find_retries()}): looking again")
                    shot = screenshot
                    continue
                sub_result["status"] = "needs_regrounding"
                sub_result["error"] = f"step_not_resolved: {node!r} ({decision['why']})" + \
                    (f" (searched {finds} more time(s))" if finds else "")
                sub_result["ungrounded_step"] = node
                return sub_result
            if decision["action"] == "finish":
                sub_result["status"] = "completed"
                sub_result["finish_reason"] = decision["why"]
                return sub_result
            if decision["action"] == "ask_user":
                # Only the user can decide (two matching chats, a missing detail): stop and ask. The gateway shows
                # the question as is and runs the task again with the answer.
                q = decision["params"]["question"]
                sub_result["status"] = "needs_input"
                sub_result["question"] = q
                sub_result["error"] = f"need your input: {q}"
                return sub_result

            sigs.append(_sig(decision))
            if len(sigs) >= STUCK_AFTER and len(set(sigs[-STUCK_AFTER:])) == 1:
                sub_result["status"] = "failed"
                sub_result["error"] = f"stuck: repeated {decision['action']} {STUCK_AFTER} times with no progress"
                return sub_result

            if decision["action"] == "wait":
                # No input is sent, so neither Safety nor an executor is involved. It uses up one action.
                secs = decision["params"]["seconds"]
                print(f"[worker] waiting {secs} s for {app}")
                sub_result.setdefault("waits", []).append(secs)
                if not _wait(secs):
                    sub_result["status"] = "cancelled"
                    sub_result["error"] = "cancelled by the user"
                    return sub_result
                ok, exec_result = True, None
                break

            ok, exec_result = _perform(decision, app, task_id, safety, sub_result, ctx,
                                       f"{decision['action']}: {decision['why']}", session_id, task_goal)
            if ok:
                # chained key presses (type ... then enter): each one goes through the target guard, Safety and the
                # executor like any action; the chain stops at the first one that is not done.
                for i, step in enumerate(decision.get("then") or []):
                    if control.cancelled():
                        sub_result["status"] = "cancelled"
                        sub_result["error"] = "cancelled by the user"
                        return sub_result
                    follow = {"status": "ok", "action": "press", "element": None, "params": dict(step),
                              "why": f"then after {decision['action']}", "decider": decision["decider"],
                              "observation_id": decision.get("observation_id")}
                    ok2, exec2 = _perform(follow, app, task_id, safety, sub_result, ctx,
                                          f"press {'+'.join(step['keys'])}: then #{i + 1}", session_id, task_goal)
                    if not ok2:
                        return sub_result
                    exec_result = exec2
                    decision["why"] += f"; then pressed {'+'.join(step['keys'])}"
                break
            if _relook(sub_result, relooks):
                relooks += 1
                sigs.pop()                               # a refused action is not a repeat of a done one
                shot = screenshot
                continue
            return sub_result
        acted_on = seen_now
        history.append(f"{len(history) + 1}. {decision['action']} "
                       f"{(decision.get('element') or {}).get('id') or ''} {decision['why']}".strip())
        # look at the screen the executor just left, when it gives one
        shot = (exec_result or {}).get("screenshot_after_ref") or screenshot

    sub_result["status"] = "failed"
    sub_result["error"] = f"max_actions_exhausted: {max_actions} actions and the sub-goal is not finished"
    return sub_result


def _run_steps(app, node, steps, task_id, screenshot, scenario, flag, session_id="", task_goal="") -> dict:
    """No model: one action per step (the old behaviour, legacy prefix parser), with the same bounded re-look."""
    sub_result = {"app": app, "node": node, "status": "running", "steps_done": [], "mode": "steps"}
    safety = get_safety()
    for step in steps:
        relooks = 0
        while True:
            if control.cancelled():
                sub_result["status"] = "cancelled"
                sub_result["error"] = "cancelled by the user"
                return sub_result
            ctx = perceive_screen(app, step, screenshot, scenario)
            if not _observe(sub_result, ctx):
                return sub_result
            decision = decide_action(step, app, node, ctx, flag=flag)
            decision["observation_id"] = ctx.get("screenshot_id")
            if decision.get("status") in {"provider_failure", "worker_failure"}:
                sub_result["status"] = "provider_failed"
                sub_result["error"] = decision.get("why", "LLM provider failed")
                sub_result["provider_failure"] = decision.get("failure") or {}
                sub_result["retryable"] = not bool(sub_result.get("actions"))
                return sub_result
            if decision["status"] != "ok":
                sub_result["status"] = "needs_regrounding"
                sub_result["error"] = f"step_not_resolved: {step!r} ({decision['why']})"
                sub_result["ungrounded_step"] = step
                return sub_result
            ok, _ = _perform(decision, app, task_id, safety, sub_result, ctx, step, session_id, task_goal)
            if ok:
                break
            if _relook(sub_result, relooks):
                relooks += 1
                continue
            return sub_result
    sub_result["status"] = "completed"
    return sub_result


def run_app_subgraph(app: str, node: str, steps: list, task_id: str,
                     screenshot=None, scenario: str = None, flag: str = None,
                     max_actions: int = None, session_id: str = "", task_goal: str = "") -> dict:
    """`steps` are HINTS written by the planner. With a model the worker loops on the live screen;
    without one it falls back to one action per step."""
    if isinstance(steps, str):   # guard: a bare string must not be iterated char-by-char
        steps = [steps]
    use_loop = llm.available() and os.getenv("NELLY_ACTION_DECIDER", "").lower() != "legacy"
    if use_loop:
        res = _run_loop(app, node, steps, task_id, screenshot, scenario, flag, max_actions or MAX_ACTIONS,
                        session_id, task_goal)
    else:
        res = _run_steps(app, node, steps, task_id, screenshot, scenario, flag, session_id, task_goal)
    if res.get("status") not in ("completed", "dry_run"):
        # The reason must be visible where the person is looking (it used to show only in the saved trace).
        print(f"[worker] {app}: stopped with status {res.get('status')}: {str(res.get('error') or 'no error text')[:240]}")
    return res
