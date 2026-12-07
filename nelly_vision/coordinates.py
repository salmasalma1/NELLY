"""Coordinate manager: the one place that converts between coordinate frames (see contracts/perception.py).

    normalised (0-1, screenshot)  --denormalize-->  screenshot px  --+ screen.left/top-->  virtual-desktop px
    window-relative px            --+ window.left/top----------------------------------->  virtual-desktop px

Physical-pixel convention: the process is per-monitor DPI aware (V2), so mss captures, window
rects (DwmGetWindowAttribute / GetWindowRect) and SetCursorPos all speak virtual-desktop
physical pixels. Nothing here multiplies by a DPI factor. If the process is not per-monitor
aware, Windows virtualises those numbers per monitor, so resolve_target_point() refuses to
produce a point instead of clicking in the wrong place.

The virtual desktop's origin is the primary monitor's top-left; monitors left of or above it
have negative coordinates, which every function here handles as ordinary integers.

resolve_target_point() is what the executor calls. It returns a point or raises TargetRejected:
unknown element, invalid box, stale observation, window gone / minimised / resized, point off
every monitor or outside the window, or a capture frame that does not match the monitor (the
sign of a DPI-unaware capture, i.e. scaling applied twice or not at all).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Literal

from contracts.perception import BBoxNorm, ScreenInfo, ScreenObservation, check_bbox_norm

Rect = tuple[int, int, int, int]          # left, top, right, bottom (right / bottom exclusive)
PxBox = tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels of some frame
DpiAwareness = Literal["per_monitor_v2", "per_monitor", "system", "unaware", "not_windows"]
PER_MONITOR = {"per_monitor_v2", "per_monitor", "not_windows"}


class TargetRejected(ValueError):
    """The target cannot be turned into a safe screen point. `code` says why."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    bounds: Rect          # virtual-desktop physical px
    work_area: Rect       # without the taskbar
    dpi_scale: float      # 1.0 = 100 %
    primary: bool = False
    name: str = ""

    @property
    def width(self) -> int:
        return self.bounds[2] - self.bounds[0]

    @property
    def height(self) -> int:
        return self.bounds[3] - self.bounds[1]


@dataclass(frozen=True)
class WindowState:
    bounds: Rect          # visible frame, virtual-desktop physical px
    minimized: bool = False


@dataclass(frozen=True)
class ScreenPoint:
    """A point for the executor: virtual-desktop physical pixels."""
    x: int
    y: int
    frame: Literal["virtual_desktop_physical"] = "virtual_desktop_physical"
    monitor_index: int | None = None
    element_id: str | None = None
    box_px: PxBox | None = None                 # the target box in the same frame, after corrections
    notes: list[str] = field(default_factory=list)

    @property
    def xy(self) -> tuple[int, int]:
        return self.x, self.y


# ---------------------------------------------------------------- pure conversions
def normalize_bbox(box_px: PxBox, w: int, h: int, *, clip: bool = False) -> BBoxNorm:
    """Pixel box in a w x h frame -> [x1, y1, x2, y2] in 0-1. Raises on an invalid result
    unless clip=True (then it is clipped to the frame first)."""
    if w <= 0 or h <= 0:
        raise ValueError(f"frame size must be positive, got {w}x{h}")
    x1, y1, x2, y2 = box_px
    if clip:
        x1, x2 = min(max(x1, 0.0), w), min(max(x2, 0.0), w)
        y1, y2 = min(max(y1, 0.0), h), min(max(y2, 0.0), h)
    return check_bbox_norm((x1 / w, y1 / h, x2 / w, y2 / h))


def denormalize_bbox(bbox_norm: BBoxNorm, w: int, h: int) -> PxBox:
    """[x1, y1, x2, y2] in 0-1 -> pixel box in a w x h frame (floats, no rounding)."""
    if w <= 0 or h <= 0:
        raise ValueError(f"frame size must be positive, got {w}x{h}")
    x1, y1, x2, y2 = check_bbox_norm(tuple(bbox_norm))
    return x1 * w, y1 * h, x2 * w, y2 * h


def window_to_screen(xy: tuple[float, float], window_bounds: Rect) -> tuple[float, float]:
    """Window-relative pixel point -> virtual-desktop physical pixel point."""
    return xy[0] + window_bounds[0], xy[1] + window_bounds[1]


def screen_to_window(xy: tuple[float, float], window_bounds: Rect) -> tuple[float, float]:
    """Virtual-desktop physical pixel point -> window-relative pixel point."""
    return xy[0] - window_bounds[0], xy[1] - window_bounds[1]


def screenshot_to_screen(xy: tuple[float, float], screen: ScreenInfo) -> tuple[float, float]:
    """Screenshot pixel point -> virtual-desktop pixel point (adds the capture / crop origin)."""
    return xy[0] + screen.left, xy[1] + screen.top


def box_to_screen(box_px: PxBox, screen: ScreenInfo) -> PxBox:
    return (box_px[0] + screen.left, box_px[1] + screen.top, box_px[2] + screen.left, box_px[3] + screen.top)


def anchor_point(box: PxBox, anchor: tuple[float, float] = (0.5, 0.5), inset_px: float = 2.0) -> tuple[int, int]:
    """Point at relative position `anchor` inside `box`, kept at least inset_px from its edges
    (or at the centre when the box is too small for that). (0.5, 0.5) is the centre."""
    x1, y1, x2, y2 = box
    ax, ay = anchor
    if not (0.0 <= ax <= 1.0 and 0.0 <= ay <= 1.0):
        raise ValueError(f"anchor must be in 0-1, got {anchor}")
    x, y = x1 + ax * (x2 - x1), y1 + ay * (y2 - y1)
    lo_x, hi_x = (x1 + inset_px, x2 - inset_px) if x2 - x1 > 2 * inset_px else ((x1 + x2) / 2,) * 2
    lo_y, hi_y = (y1 + inset_px, y2 - inset_px) if y2 - y1 > 2 * inset_px else ((y1 + y2) / 2,) * 2
    # floor keeps the point inside right / bottom-exclusive boxes
    return int(min(max(x, lo_x), hi_x) // 1), int(min(max(y, lo_y), hi_y) // 1)


def inside(xy: tuple[float, float], rect: Rect | PxBox) -> bool:
    return rect[0] <= xy[0] < rect[2] and rect[1] <= xy[1] < rect[3]


def monitor_at(xy: tuple[float, float], monitors: list[MonitorInfo]) -> MonitorInfo | None:
    return next((m for m in monitors if inside(xy, m.bounds)), None)


def _size(r: Rect) -> tuple[int, int]:
    return r[2] - r[0], r[3] - r[1]


# ---------------------------------------------------------------- Windows queries
def dpi_awareness() -> DpiAwareness:
    """The calling thread's DPI awareness."""
    if sys.platform != "win32":
        return "not_windows"
    try:
        user32 = ctypes.windll.user32
        user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        ctx = user32.GetThreadDpiAwarenessContext()
        for value, name in ((-4, "per_monitor_v2"), (-3, "per_monitor"), (-2, "system"), (-1, "unaware")):
            if user32.AreDpiAwarenessContextsEqual(ctx, ctypes.c_void_p(value)):
                return name
    except Exception:
        pass
    return "unaware"


def get_monitor_metadata() -> list[MonitorInfo]:
    """Every monitor in virtual-desktop physical pixels, with its effective DPI scale."""
    if sys.platform != "win32":
        return []
    import win32api

    from .capture import set_dpi_awareness
    set_dpi_awareness()
    out = []
    for i, (hmon, _hdc, _rect) in enumerate(win32api.EnumDisplayMonitors()):
        info = win32api.GetMonitorInfo(hmon)
        scale = 1.0
        try:
            dx, dy = ctypes.c_uint(), ctypes.c_uint()
            ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(int(hmon)), 0, ctypes.byref(dx), ctypes.byref(dy))
            scale = dx.value / 96.0
        except Exception:
            pass
        out.append(MonitorInfo(index=i, bounds=tuple(info["Monitor"]), work_area=tuple(info["Work"]),
                               dpi_scale=scale, primary=bool(info.get("Flags", 0) & 1),
                               name=str(info.get("Device", ""))))
    return out


def get_window_bounds(hwnd: int | None) -> WindowState | None:
    """Visible frame of a window (DWM extended frame bounds, i.e. without the invisible resize
    border that GetWindowRect includes on Windows 10/11). None when the window is gone or
    its bounds cannot be read (some elevated or UWP hosts)."""
    if not hwnd or sys.platform != "win32":
        return None
    try:
        import win32gui
        if not win32gui.IsWindow(hwnd):
            return None
        minimized = bool(win32gui.IsIconic(hwnd))
        rect = ctypes.wintypes.RECT()
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                                        ctypes.byref(rect), ctypes.sizeof(rect))
        bounds = (rect.left, rect.top, rect.right, rect.bottom) if hr == 0 else tuple(win32gui.GetWindowRect(hwnd))
        if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
            return None
        return WindowState(bounds=bounds, minimized=minimized)
    except Exception:
        return None


def window_root_at(x: int, y: int) -> int:
    """Return the top-level HWND at a virtual-desktop physical point; fail closed on errors."""
    if sys.platform != "win32":
        raise OSError("WindowFromPoint is only available on Windows")
    import win32gui

    child = win32gui.WindowFromPoint((int(x), int(y)))
    if not child or not win32gui.IsWindow(child):
        raise OSError(f"no valid window at ({x}, {y})")
    root = win32gui.GetAncestor(child, 2)  # GA_ROOT
    if not root or not win32gui.IsWindow(root):
        raise OSError(f"could not resolve a valid root window at ({x}, {y})")
    return int(root)


def _window_brief(hwnd: int) -> str:
    """' [notepad.exe pid=123 class=Notepad title=...]' for a refusal message; '' when it cannot be read.
    The name of whatever covers the target is the one fact needed to diagnose an occluded click."""
    try:
        import psutil
        import win32gui
        import win32process
        pid = win32process.GetWindowThreadProcessId(int(hwnd))[1]
        return (f" [{psutil.Process(pid).name()} pid={pid} class={win32gui.GetClassName(int(hwnd))!r} "
                f"title={win32gui.GetWindowText(int(hwnd))!r}]")
    except Exception:                                               # noqa: BLE001
        return ""


def _same_root_owner(actual_hwnd: int, observed_hwnd: int) -> bool:
    """Accept different HWNDs only when Windows proves they share GA_ROOTOWNER."""
    try:
        actual = int(actual_hwnd or 0)
        observed = int(observed_hwnd or 0)
        if actual <= 0 or observed <= 0:
            return False

        import win32gui

        actual_owner = win32gui.GetAncestor(actual, 3)  # GA_ROOTOWNER
        observed_owner = win32gui.GetAncestor(observed, 3)
        return bool(actual_owner and observed_owner and actual_owner == observed_owner)
    except Exception:
        return False


# ---------------------------------------------------------------- the manager
class CoordinateManager:
    """Turns a target in an observation into a checked virtual-desktop point.

    Window handling: an element inside the observed window is re-anchored to the window's
    *current* bounds (window-relative grounding), so a moved window is followed. A resized
    window changes the layout in ways a linear scale cannot predict, so by default it is
    rejected (re-perceive); resize_policy="scale" maps proportionally instead. Elements outside
    the window (taskbar, other apps) stay in desktop coordinates. Windows whose bounds cannot
    be read fall back to the screenshot frame with a note.
    """

    def __init__(self, *, monitors: Callable[[], list[MonitorInfo]] = get_monitor_metadata,
                 window_state: Callable[[int | None], WindowState | None] = get_window_bounds,
                 window_at: Callable[[int, int], int] = window_root_at,
                 awareness: Callable[[], DpiAwareness] = dpi_awareness,
                 clock: Callable[[], float] = time.time, max_age_s: float = 15.0,
                 move_tolerance_px: int = 2, resize_policy: Literal["reject", "scale"] = "reject",
                 anchor: tuple[float, float] = (0.5, 0.5), inset_px: float = 2.0):
        self.monitors_fn, self.window_state_fn, self.window_at_fn = monitors, window_state, window_at
        self.awareness_fn = awareness
        self.clock, self.max_age_s, self.move_tol = clock, max_age_s, move_tolerance_px
        self.resize_policy, self.anchor, self.inset_px = resize_policy, anchor, inset_px

    def target_box(self, obs: ScreenObservation, element_id: str | None = None,
                   bbox_norm: BBoxNorm | None = None) -> PxBox:
        """The target's box in virtual-desktop pixels as observed (no window correction)."""
        if element_id is not None:
            el = obs.element(element_id)
            if el is None:
                raise TargetRejected("unknown_element", f"{element_id} is not in observation {obs.screenshot_id}")
            bbox_norm = el.bbox_norm
        if bbox_norm is None:
            raise TargetRejected("no_target", "give an element_id or a bbox_norm")
        try:
            px = denormalize_bbox(bbox_norm, obs.screen.w, obs.screen.h)
        except ValueError as exc:
            raise TargetRejected("invalid_bbox", str(exc)) from None
        return box_to_screen(px, obs.screen)

    def resolve_target_point(self, obs: ScreenObservation, element_id: str | None = None, *,
                             bbox_norm: BBoxNorm | None = None, anchor: tuple[float, float] | None = None,
                             now: float | None = None) -> ScreenPoint:
        notes: list[str] = []
        awareness = self.awareness_fn()
        if awareness not in PER_MONITOR:
            raise TargetRejected("dpi_unaware", f"process DPI awareness is {awareness!r}; call "
                                 "capture.set_dpi_awareness() before importing pyautogui")

        age = (now if now is not None else self.clock()) - obs.captured_at.astimezone(timezone.utc).timestamp()
        if age > self.max_age_s:
            raise TargetRejected("stale", f"observation is {age:.1f} s old (max {self.max_age_s} s): re-perceive")

        if obs.source != "live_capture":
            raise TargetRejected("offline_observation", "offline image observations cannot resolve to live coordinates")
        if (obs.screen.monitor_index is None or obs.screen.captured_at is None or
                obs.screen.frame not in {"monitor", "window", "region"} or
                obs.screen.dpi_scale <= 0 or obs.window is None or obs.window.hwnd is None or obs.window.hwnd <= 0 or
                obs.window.bounds is None):
            raise TargetRejected("missing_live_metadata", "live resolution requires capture time, monitor identity, "
                                 "origin/frame, DPI, and a window handle with bounds")

        box = self.target_box(obs, element_id, bbox_norm)
        monitors = self.monitors_fn()
        if not monitors:
            raise TargetRejected("monitor_unavailable", "cannot validate live coordinates without monitor metadata")
        capture_monitor = next((m for m in monitors if m.index == obs.screen.monitor_index), None)
        if capture_monitor is None:
            raise TargetRejected("monitor_unknown", f"monitor {obs.screen.monitor_index} is unavailable")

        if obs.screen.frame == "monitor" and obs.screen.monitor_index is not None:
            if ((capture_monitor.width, capture_monitor.height) != (obs.screen.w, obs.screen.h)
                    or capture_monitor.bounds[:2] != (obs.screen.left, obs.screen.top)):
                raise TargetRejected("frame_mismatch", f"screenshot {obs.screen.w}x{obs.screen.h} at "
                                     f"({obs.screen.left},{obs.screen.top}) does not match monitor "
                                     f"{capture_monitor.index} {capture_monitor.bounds}: capture was not physical-pixel")

        win_now: Rect | None = None
        win = obs.window
        if win is not None and win.bounds is not None:
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            in_window = inside((cx, cy), win.bounds)
            state = self.window_state_fn(win.hwnd) if win.hwnd else None
            if win.hwnd and state is None and in_window:
                raise TargetRejected("window_gone", f"window {win.title!r} is closed or its bounds are unreadable")
            if state is not None and state.minimized and in_window:
                raise TargetRejected("window_minimized", f"window {win.title!r} is minimised")
            if state is not None and in_window:
                win_now = state.bounds
                box = self._follow_window(box, win.bounds, win_now, notes)
            elif state is None:
                notes.append("window bounds unavailable: screenshot-relative mapping")
        elif win is None or win.bounds is None:
            notes.append("no window bounds: screenshot-relative mapping")

        x, y = anchor_point(box, anchor or self.anchor, self.inset_px)
        mon = monitor_at((x, y), monitors) if monitors else None
        if monitors and mon is None:
            raise TargetRejected("off_screen", f"({x}, {y}) is on no monitor")
        if win_now is not None and not inside((x, y), win_now):
            raise TargetRejected("off_window", f"({x}, {y}) is outside the window {win_now}")
        if win is not None and win.hwnd is not None and win.bounds is not None and inside((x, y), win_now or win.bounds):
            try:
                actual_root = self.window_at_fn(x, y)
            except Exception as exc:
                raise TargetRejected("window_check_failed", f"could not verify the window at ({x}, {y}): {exc}") from None
            if actual_root != win.hwnd:
                if not _same_root_owner(actual_root, win.hwnd):
                    raise TargetRejected("occluded", f"target point belongs to window {actual_root}"
                                         f"{_window_brief(actual_root)}, not observed window {win.hwnd}")
                notes.append("target window shares the observed window's verified Win32 root owner")
        return ScreenPoint(x, y, monitor_index=mon.index if mon else None, element_id=element_id,
                           box_px=box, notes=notes)

    def _follow_window(self, box: PxBox, then: Rect, now: Rect, notes: list[str]) -> PxBox:
        (w0, h0), (w1, h1) = _size(then), _size(now)
        dx, dy = now[0] - then[0], now[1] - then[1]
        if abs(w1 - w0) > self.move_tol or abs(h1 - h0) > self.move_tol:
            if self.resize_policy == "reject":
                raise TargetRejected("window_resized", f"window resized {w0}x{h0} -> {w1}x{h1}: re-perceive")
            sx, sy = w1 / w0, h1 / h0
            notes.append(f"window resized {w0}x{h0} -> {w1}x{h1}: scaled (approximate)")
            return (now[0] + (box[0] - then[0]) * sx, now[1] + (box[1] - then[1]) * sy,
                    now[0] + (box[2] - then[0]) * sx, now[1] + (box[3] - then[1]) * sy)
        if abs(dx) > self.move_tol or abs(dy) > self.move_tol:
            notes.append(f"window moved by ({dx}, {dy}): target followed")
            return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy
        return box


# ---------------------------------------------------------------- executor bridge
def ensure_physical_input() -> DpiAwareness:
    """Call once in the executor process before any pyautogui import / mouse call.

    pyautogui calls SetProcessDPIAware() (system-aware, not per-monitor) when it is imported;
    whichever call comes first wins, so on mixed-DPI setups import order decides where clicks
    land. Raises if the process did not end up per-monitor aware."""
    from .capture import set_dpi_awareness
    set_dpi_awareness()
    state = dpi_awareness()
    if state not in PER_MONITOR:
        raise RuntimeError(f"process DPI awareness is {state!r}, need per-monitor: import nelly_vision.capture "
                           "and call set_dpi_awareness() before pyautogui")
    return state


def move_cursor(point: ScreenPoint) -> tuple[int, int]:
    """Put the cursor on a checked point with SetCursorPos (accepts negative virtual-desktop
    coordinates, unlike some pyautogui checks) and return where it ended up. The click itself
    stays with the executor, e.g. pyautogui.click() without coordinates."""
    import win32api
    win32api.SetCursorPos(point.xy)
    return tuple(win32api.GetCursorPos())


def observation_age_s(obs: ScreenObservation, now: float | None = None) -> float:
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    return now - obs.captured_at.astimezone(timezone.utc).timestamp()
