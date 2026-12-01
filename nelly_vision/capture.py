"""DPI-aware screen capture (Windows): the monitor under the foreground window, in physical pixels.

Call set_dpi_awareness() once at start-up, before any window or screen call; otherwise a 150 %
display reports window rects at 2/3 size and every click lands in the wrong place.
"""
from __future__ import annotations

import ctypes
import sys
import time
from datetime import datetime, timezone
from uuid import uuid4

from PIL import Image

from contracts.perception import ScreenInfo, WindowInfo

_AWARE = False


def set_dpi_awareness() -> None:
    global _AWARE
    if _AWARE or sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    _AWARE = True


def _mss():
    import mss
    return mss.MSS() if hasattr(mss, "MSS") else mss.mss()   # mss >= 10 renamed the class


def new_screenshot_id() -> str:
    return f"s{time.strftime('%Y%m%d%H%M%S')}_{uuid4().hex[:6]}"


def foreground_window() -> WindowInfo | None:
    """Read the foreground HWND and enrich it with Win32 ownership/process metadata."""
    if sys.platform != "win32":
        return None
    set_dpi_awareness()
    from .win32_state import foreground_snapshot
    return foreground_snapshot()


def _monitor_dpi_scale(x: int, y: int) -> float:
    try:
        user32, shcore = ctypes.windll.user32, ctypes.windll.shcore

        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        hmon = user32.MonitorFromPoint(POINT(x, y), 2)  # MONITOR_DEFAULTTONEAREST
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx), ctypes.byref(dy))  # MDT_EFFECTIVE_DPI
        return dx.value / 96.0
    except Exception:
        return 1.0


def _monitor_index(left: int, top: int, w: int, h: int) -> int | None:
    from .coordinates import get_monitor_metadata
    try:
        cx, cy = left + w // 2, top + h // 2
        return next((m.index for m in get_monitor_metadata()
                     if m.bounds[0] <= cx < m.bounds[2] and m.bounds[1] <= cy < m.bounds[3]), None)
    except Exception:
        return None


def capture_screen() -> tuple[Image.Image, ScreenInfo, WindowInfo | None]:
    """Screenshot of the monitor holding the foreground window's centre."""
    set_dpi_awareness()
    window = foreground_window()
    with _mss() as sct:
        monitors = sct.monitors[1:]
        mon = monitors[0]
        if window and window.bounds:
            cx = (window.bounds[0] + window.bounds[2]) // 2
            cy = (window.bounds[1] + window.bounds[3]) // 2
            mon = next((m for m in monitors if m["left"] <= cx < m["left"] + m["width"]
                        and m["top"] <= cy < m["top"] + m["height"]), mon)
        shot = sct.grab(mon)
        captured_at = datetime.now(timezone.utc)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    screen = ScreenInfo(w=img.width, h=img.height, left=mon["left"], top=mon["top"], frame="monitor",
                        dpi_scale=_monitor_dpi_scale(mon["left"] + 1, mon["top"] + 1),
                        monitor_index=_monitor_index(mon["left"], mon["top"], img.width, img.height),
                        captured_at=captured_at)
    return img, screen, window


def capture_window(window: WindowInfo | None = None) -> tuple[Image.Image, ScreenInfo, WindowInfo | None]:
    """Screenshot cropped to a window's visible frame. ScreenInfo.left/top keep the crop origin, so
    bbox_norm stays relative to this image and coordinates.py adds the origin back.
    Falls back to capture_screen() when the window has no readable bounds."""
    set_dpi_awareness()
    window = window or foreground_window()
    if window is None or window.bounds is None or window.minimized:
        return capture_screen()
    l, t, r, b = window.bounds
    with _mss() as sct:
        shot = sct.grab({"left": l, "top": t, "width": r - l, "height": b - t})
        captured_at = datetime.now(timezone.utc)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    screen = ScreenInfo(w=img.width, h=img.height, left=l, top=t, frame="window",
                        dpi_scale=window.dpi_scale or _monitor_dpi_scale(l + 1, t + 1),
                        monitor_index=_monitor_index(l, t, img.width, img.height), captured_at=captured_at)
    return img, screen, window
