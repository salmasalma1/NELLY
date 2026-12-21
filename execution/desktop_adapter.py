"""
INTERIM executor. Replaces nothing: it stands in until the desktop executor becomes the default.

    execute(request: dict) -> dict      # request = 03_ExecutionRequest, result = 04_ExecutionResult

Rules this file keeps (the worker and Safety rely on them):
  * it is LABELLED interim: strategy_used = "interim_pyautogui"
  * it never judges success: verification_status is always "not_verified" (Verify decides, from a new screenshot)
  * it NEVER computes pixels from a box. The click point comes from the vision package's coordinate manager through
    vision.vision_adapter.resolve_point(); if that is not wired or refuses (stale, window moved...), nothing is clicked
  * only click / double_click / type / press / scroll / open_app / focus_window are implemented. open_app starts ONLY
    the programs in the app catalog (knowledge/apps.py: fixed launch methods, no shell, nothing from the model). focus_window brings an EXISTING window of the step's app to the front (found
    by process name, never by a title the model wrote); it never starts anything. Anything else is reported as
    "failed: not supported", never faked
  * stop switch is checked first; the pyautogui corner failsafe is ON (mouse to a screen corner = stop everything)
  * DRY RUN IS THE DEFAULT: nothing moves unless NELLY_LIVE_INPUT=1 is set (and pyautogui exists); the result says dry_run
  * typed text is never written to the result
"""
import os
import tempfile
import time

from graph import control

STRATEGY = "interim_pyautogui"
SUPPORTED = ("click", "double_click", "type", "press", "scroll", "open_app", "focus_window")


def supported_actions() -> tuple[str, ...]:
    """Actions genuinely implemented by this adapter; consumed by Worker validation and prompts."""
    return SUPPORTED
# The model NEVER supplies a command, only an app NAME. Only these names can be started.
OPENABLE = {"notepad": "notepad.exe", "file explorer": "explorer.exe", "explorer": "explorer.exe",
            "calculator": "calc.exe"}
OPEN_WAIT_S = float(os.getenv("NELLY_OPEN_WAIT", "2.5"))     # let the new window appear and take focus
PAUSE_S = float(os.getenv("NELLY_ACTION_PAUSE", "0.4"))
SETTLE_S = float(os.getenv("NELLY_SETTLE", "0.6"))        # let the UI react before the "after" screenshot


def _load_pyautogui():
    try:
        import pyautogui                                   # noqa: PLC0415
        pyautogui.FAILSAFE = True                          # mouse to a corner = FailSafeException
        pyautogui.PAUSE = PAUSE_S
        return pyautogui
    except Exception:                                      # noqa: BLE001
        return None


def live_requested() -> bool:
    """Real mouse and keyboard only when asked for, in writing: NELLY_LIVE_INPUT=1 (and NELLY_DRY_RUN not set)."""
    on = lambda k: os.getenv(k, "").lower() in ("1", "true", "yes")          # noqa: E731
    return on("NELLY_LIVE_INPUT") and not on("NELLY_DRY_RUN")

def execution_mode() -> str:
    """Return the actual mode this adapter will use."""
    if not live_requested():
        return "dry_run"

    return "live" if _load_pyautogui() is not None else "dry_run"

def _dry_requested() -> bool:
    return not live_requested()


def _result(req, status, t0, error=None, **output):
    return {"action_id": req.get("action_id"), "task_id": req.get("task_id"), "status": status,
            "verification_status": "not_verified", "strategy_used": STRATEGY,
            "duration_ms": int((time.time() - t0) * 1000), "output": output, "error": error,
            "screenshot_after_ref": output.pop("_shot", None)}


def _point(req):
    """Click point from the vision package's coordinate manager. Returns ((x, y), None) or (None, (code, text))."""
    from vision import vision_adapter                      # noqa: PLC0415
    params = req.get("parameters") or {}
    try:
        return vision_adapter.resolve_point(req.get("target_element_id"), params.get("bbox_norm"),
                                            req.get("observation_id")), None
    except vision_adapter.TargetRejected as e:
        return None, (getattr(e, "code", "rejected"), str(e))
    except NotImplementedError as e:
        return None, ("resolver_not_wired", str(e))
    except Exception as e:                                 # noqa: BLE001
        return None, ("resolver_error", f"{type(e).__name__}: {e}")


def _shot(pg, req):
    try:
        d = os.path.join(os.getenv("NELLY_SHOTS_DIR") or tempfile.gettempdir(), "nelly_shots")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{req.get('action_id')}.png")
        time.sleep(SETTLE_S)
        pg.screenshot(path)
        return path
    except Exception:                                      # noqa: BLE001
        return None


def _layout_free(pg) -> bool:
    """True = type and press through execution/win_input.py: Unicode characters and fixed key codes, right in ANY
    keyboard layout. pyautogui's own typing breaks with an Arabic layout (letters -> nothing, only spaces arrive;
    Ctrl+V and Ctrl+K never reach the app). Only for the real pyautogui on Windows (a fake one in a test keeps its
    calls). NELLY_LAYOUT_FREE_KEYS=0 goes back to pyautogui's typing."""
    if os.getenv("NELLY_LAYOUT_FREE_KEYS", "1").strip().lower() in ("0", "off", "false", "no"):
        return False
    from execution import win_input                        # noqa: PLC0415
    return win_input.available() and getattr(pg, "__name__", "") == "pyautogui"


def _press_keys(pg, keys: list):
    if _layout_free(pg):
        from execution import win_input                    # noqa: PLC0415
        getattr(pg, "failSafeCheck", lambda: None)()
        win_input.press_keys(keys)
        time.sleep(PAUSE_S)
        return
    pg.hotkey(*keys) if len(keys) > 1 else pg.press(keys[0])


def _type_text(pg, text: str):
    if _layout_free(pg):
        from execution import win_input                    # noqa: PLC0415
        try:
            win_input.type_text(text, should_stop=control.cancelled,
                                failsafe=getattr(pg, "failSafeCheck", lambda: None))
        except win_input.InputError as e:
            return str(e)
        return None
    if text.isascii():
        pg.write(text, interval=0.02)
        return None
    try:                                                    # non-ASCII (Arabic...) goes through the clipboard
        import pyperclip                                    # noqa: PLC0415
        pyperclip.copy(text)
        pg.hotkey("ctrl", "v")
        return None
    except Exception as e:                                  # noqa: BLE001
        return f"non-ASCII text needs pyperclip ({type(e).__name__})"


def _open_app(req, params, pg, dry, t0):
    from knowledge import apps as catalog                   # noqa: PLC0415
    name = str(params.get("app") or "").strip()
    key = catalog.app_key(name)
    if not key:
        return _result(req, "failed", t0, f"app {name!r} is not in the app catalog ({len(catalog.APPS)} apps, "
                                          f"e.g. {', '.join(catalog.openable()[:8])}...)", reject_code="app_not_allowed")
    if dry:
        return _result(req, "success", t0, None, dry_run=True, would_open=key,
                       dry_run_reason="set NELLY_LIVE_INPUT=1 to act for real" if _dry_requested() else "pyautogui missing")
    ok, how = catalog.launch(key)                           # fixed launch methods from the catalog only
    if not ok:
        return _result(req, "failed", t0, f"{key}: {how}", reject_code="app_not_installed")
    time.sleep(OPEN_WAIT_S)
    return _result(req, "success", t0, None, opened=key, how=how, _shot=_shot(pg, req))


def _app_windows(app: str) -> list:
    """Visible top-level windows whose process belongs to `app` (vision.target_guard.app_processes). [] off Windows."""
    from vision.target_guard import app_processes, _norm_proc     # noqa: PLC0415
    procs = app_processes(app)
    if not procs:
        return []
    try:
        import psutil                                       # noqa: PLC0415
        import win32gui                                     # noqa: PLC0415
        import win32process                                 # noqa: PLC0415
    except Exception:                                       # noqa: BLE001
        return []
    found = []

    def visit(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                if _norm_proc(psutil.Process(pid).name()) in procs:
                    found.append(hwnd)
        except Exception:                                   # noqa: BLE001
            pass
        return True
    win32gui.EnumWindows(visit, None)
    return found


def _focus_window(req, pg, dry, t0):
    app = str(req.get("application") or "").strip()
    if not app:
        return _result(req, "failed", t0, "focus_window needs the step's application", reject_code="bad_request")
    if dry:
        return _result(req, "success", t0, None, dry_run=True, would_focus=app,
                       dry_run_reason="set NELLY_LIVE_INPUT=1 to act for real" if _dry_requested() else "pyautogui missing")
    windows = _app_windows(app)
    if not windows:
        return _result(req, "failed", t0, f"no open window of {app!r} to bring forward", reject_code="window_not_found")
    hwnd = windows[0]
    try:
        import win32con                                     # noqa: PLC0415
        import win32gui                                     # noqa: PLC0415
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:                                   # noqa: BLE001
            # Windows refuses SetForegroundWindow to a process that did not get the last input; one Alt tap
            # (pressed and released, no other key) lifts that lock, then try once more.
            pg.press("alt")
            win32gui.SetForegroundWindow(hwnd)
        time.sleep(SETTLE_S)
    except Exception as e:                                  # noqa: BLE001
        return _result(req, "failed", t0, f"could not bring {app!r} forward: {type(e).__name__}",
                       reject_code="executor_error")
    return _result(req, "success", t0, None, focused=app, _shot=_shot(pg, req))


def execute(req: dict) -> dict:
    t0 = time.time()
    action = (req.get("action_type") or "").lower()
    params = req.get("parameters") or {}

    if control.cancelled():
        return _result(req, "cancelled", t0, "stopped before acting")
    if action not in SUPPORTED:
        return _result(req, "failed", t0, f"{action!r} is not supported by the interim executor",
                       reject_code="unsupported_action")

    pg = _load_pyautogui()
    dry = _dry_requested() or pg is None

    if action == "open_app":
        return _open_app(req, params, pg, dry, t0)
    if action == "focus_window":
        return _focus_window(req, pg, dry, t0)

    point, rejected = (None, None)
    if action in ("click", "double_click", "type", "scroll"):
        point, rejected = _point(req)
        if rejected and not dry:
            code, text = rejected
            return _result(req, "failed", t0, f"target rejected ({code}): {text}", reject_code=code)

    if dry:
        out = {"dry_run": True, "dry_run_reason": "set NELLY_LIVE_INPUT=1 to act for real" if _dry_requested() else "pyautogui missing"}
        if point:
            out["screen_point"] = list(point)              # what WOULD be clicked: the thing to check in a dry run
        if rejected:
            out["point_error"] = f"{rejected[0]}: {rejected[1]}"
        return _result(req, "success", t0, None, **out)

    try:
        if action == "click":
            pg.click(point[0], point[1])
        elif action == "double_click":
            pg.doubleClick(point[0], point[1])
        elif action == "type":
            if "text" not in params:
                return _result(req, "failed", t0, "type without text", reject_code="bad_request")
            pg.click(point[0], point[1])                   # focus the field first
            err = _type_text(pg, str(params["text"]))
            if err:
                return _result(req, "failed", t0, err, reject_code="unsupported_text")
        elif action == "scroll":
            direction = str(params.get("direction") or "").lower()
            if direction not in ("up", "down", "left", "right") or not point:
                return _result(req, "failed", t0, "scroll needs a direction and an element", reject_code="bad_request")
            notches = max(1, min(15, int(params.get("amount") or 5)))
            pg.moveTo(point[0], point[1])
            (pg.scroll if direction in ("up", "down") else pg.hscroll)(
                notches * 120 * (1 if direction in ("up", "right") else -1))
        elif action == "press":
            keys = params.get("keys") or []
            if not keys:
                return _result(req, "failed", t0, "press without keys", reject_code="bad_request")
            _press_keys(pg, keys)
    except pg.FailSafeException:
        control.cancel()                                   # corner failsafe = stop the whole run
        return _result(req, "cancelled", t0, "failsafe: mouse moved to a screen corner")
    except InterruptedError:                               # the stop switch, between chunks of typed text
        return _result(req, "cancelled", t0, "stopped while typing")
    except Exception as e:                                 # noqa: BLE001
        return _result(req, "failed", t0, f"{type(e).__name__}: {e}", reject_code="executor_error")

    out = {"screen_point": list(point)} if point else {}
    out["_shot"] = _shot(pg, req)
    return _result(req, "success", t0, None, **out)
