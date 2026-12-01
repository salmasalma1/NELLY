"""
Target guard: a pointer target must lie inside the window of the application the step names.

    check_target(element, observation, app, live) -> (ok, reason)

`observation` is a ScreenObservation dict or the worker's context: it needs `window` (process, bounds) and
`screen` (w, h, left, top), exactly as the vision package names them. A refusal reason always starts with
"target_outside_window". Used by the worker (before Safety and the executor) and by the executor bridge.

Why: grounding can pick an element of ANOTHER window on the screen (the capture is the whole monitor), and the vision package's
CoordinateManager accepts points outside the observed window, so the click would land in a different app.
"""
import math
from typing import Optional, Tuple

REASON = "target_outside_window"

# Application name (as the planner / schema writes it) -> process names of its windows, without ".exe".
APP_PROCESSES = {
    "notepad": {"notepad"},
    "file explorer": {"explorer"},
    "explorer": {"explorer"},
    "calculator": {"calculatorapp", "calculator"},
    "chrome": {"chrome"},
    "google chrome": {"chrome"},
    "edge": {"msedge"},
    "microsoft edge": {"msedge"},
}


_ALIASES = {
    "notepad.exe": "notepad", "windows notepad": "notepad",
    "windows explorer": "file explorer", "explorer.exe": "explorer",
    "chrome.exe": "chrome", "msedge.exe": "edge", "edge.exe": "edge",
    "calc": "calculator", "calc.exe": "calculator", "calculator.exe": "calculator", "windows calculator": "calculator",
}


def _norm_proc(name) -> str:
    """Process name without folder or ".exe": "C:\\Windows\\notepad.exe" -> "notepad"."""
    import ntpath
    n = ntpath.basename(str(name or "").strip().lower())
    return n[:-4] if n.endswith(".exe") else n


def app_processes(app) -> set:
    """Process names (no .exe) of a known application; empty when the application is unknown.
    The local table first, then the shared app catalog (knowledge/apps.py: Discord, Word, Spotify, ...)."""
    key = str(app or "").strip().lower()
    local = APP_PROCESSES.get(_ALIASES.get(key, key))
    if local:
        return set(local)
    try:
        from knowledge.apps import processes as _catalog_processes      # noqa: PLC0415
        return {_norm_proc(p) for p in _catalog_processes(app)}
    except Exception:                                                     # noqa: BLE001
        return set()


def _centre_px(element: dict, screen: dict) -> Optional[Tuple[float, float]]:
    """Physical-screen centre of the element, or None when the box or the screen frame is missing or malformed."""
    if not isinstance(element, dict) or not isinstance(screen, dict):
        return None
    box = element.get("bbox_norm")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
        w, h = float(screen.get("w")), float(screen.get("h"))
        left, top = float(screen.get("left", 0)), float(screen.get("top", 0))
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2, w, h, left, top)):
        return None
    if w <= 0 or h <= 0 or not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
        return None
    return (left + (x1 + x2) * 0.5 * w, top + (y1 + y2) * 0.5 * h)


def _window_owned_by_app(window: dict, processes: set) -> bool:
    """A dialog shown by another process (e.g. a brokered file picker) counts as the app's window only when Win32
    proves that its root owner belongs to the app. Any doubt (no hwnd, not Windows, an error) -> False."""
    try:
        hwnd = int((window or {}).get("hwnd") or 0)
        if not hwnd or not processes:
            return False
        import psutil
        import win32gui
        import win32process
        root_owner = win32gui.GetAncestor(hwnd, 3)                 # GA_ROOTOWNER
        if not root_owner:
            return False
        pid = win32process.GetWindowThreadProcessId(root_owner)[1]
        return _norm_proc(psutil.Process(pid).name()) in processes
    except Exception:                                               # noqa: BLE001
        return False


def check_target(element: Optional[dict], observation: Optional[dict], app: Optional[str],
                 live: bool) -> Tuple[bool, Optional[str]]:
    """(True, None) when the target may be used; (False, "target_outside_window: ...") when it may not.
    Live runs must PROVE the target is inside the app's window; a dry run on a fake / file screen without
    window bounds is allowed (nothing can be clicked). No pointer target (keyboard actions, open_app) -> allowed.
    The window's right and bottom edges are exclusive, as in the vision package's CoordinateManager."""
    if not element:
        return True, None
    if not isinstance(element, dict):
        return False, f"{REASON}: invalid target element"
    obs = observation if isinstance(observation, dict) else {}
    window = obs.get("window") if isinstance(obs.get("window"), dict) else {}
    eid = element.get("id") or element.get("element_id")

    procs = app_processes(app)
    seen = _norm_proc(window.get("process"))
    if procs and seen and seen not in procs and not _window_owned_by_app(window, procs):
        return False, (f"{REASON}: the screen was read from {window.get('process')!r}, not {app!r}; "
                       f"element {eid} belongs to another window")

    centre = _centre_px(element, obs.get("screen") if isinstance(obs.get("screen"), dict) else {})
    bounds = window.get("bounds")
    if centre is None or not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        if live:
            return False, (f"{REASON}: window bounds or element box unknown, cannot prove that element {eid} is "
                           f"inside {app or 'the target app'}")
        return True, None
    try:
        left, top, right, bottom = (float(v) for v in bounds)
    except (TypeError, ValueError, OverflowError):
        return False, f"{REASON}: window bounds are malformed: {list(bounds)}"
    if not all(math.isfinite(v) for v in (left, top, right, bottom)) or right <= left or bottom <= top:
        return False, f"{REASON}: window bounds are invalid: {list(bounds)}"
    cx, cy = centre
    if not (left <= cx < right and top <= cy < bottom):
        return False, (f"{REASON}: element {eid} centre ({cx:.0f}, {cy:.0f}) is outside the "
                       f"{window.get('process') or 'target'} window {list(bounds)}")
    return True, None
