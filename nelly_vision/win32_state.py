"""Authoritative Win32 window/process/focus metadata for Hybrid Perception.

This module never sends input. It provides a fresh, auditable snapshot of the foreground
window and its Win32 ownership family so perception and the executor can bind a screen to
an application without guessing from pixels or process names alone.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import ntpath
import sys
from dataclasses import dataclass
from typing import Any

from contracts.perception import WindowInfo

GA_ROOT = 2
GA_ROOTOWNER = 3
GW_OWNER = 4


def _proc_name(pid: int | None) -> str:
    if not pid:
        return ""
    try:
        import psutil
        return ntpath.basename(psutil.Process(int(pid)).name()).lower()
    except Exception:
        return ""


def _pid_for(hwnd: int) -> tuple[int | None, int | None]:
    try:
        import win32process
        tid, pid = win32process.GetWindowThreadProcessId(int(hwnd))
        return (int(tid) or None, int(pid) or None)
    except Exception:
        return None, None


def _thread_focus(thread_id: int | None) -> tuple[int | None, int | None]:
    """Return (active HWND, keyboard-focus HWND) for the window's GUI thread."""
    if not thread_id or sys.platform != "win32":
        return None, None
    try:
        class GUITHREADINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.DWORD),
                ("flags", ctypes.wintypes.DWORD),
                ("hwndActive", ctypes.wintypes.HWND),
                ("hwndFocus", ctypes.wintypes.HWND),
                ("hwndCapture", ctypes.wintypes.HWND),
                ("hwndMenuOwner", ctypes.wintypes.HWND),
                ("hwndMoveSize", ctypes.wintypes.HWND),
                ("hwndCaret", ctypes.wintypes.HWND),
                ("rcCaret", ctypes.wintypes.RECT),
            ]
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        ok = ctypes.windll.user32.GetGUIThreadInfo(int(thread_id), ctypes.byref(info))
        if not ok:
            return None, None
        active = int(info.hwndActive or 0) or None
        focused = int(info.hwndFocus or 0) or None
        return active, focused
    except Exception:
        return None, None


def _related_top_level_hwnds(root_owner: int, limit: int = 24) -> tuple[int, ...]:
    """Enumerate visible top-level windows owned by the same root owner."""
    try:
        import win32gui
        found: list[int] = []
        def visit(hwnd, _):
            try:
                if win32gui.IsWindowVisible(hwnd):
                    root = int(win32gui.GetAncestor(hwnd, GA_ROOTOWNER) or 0)
                    if root == int(root_owner):
                        found.append(int(hwnd))
            except Exception:
                pass
            return len(found) < limit
        win32gui.EnumWindows(visit, None)
        return tuple(found[:limit])
    except Exception:
        return (int(root_owner),) if root_owner else ()


def snapshot_window(hwnd: int | None = None, *, foreground_hwnd: int | None = None) -> WindowInfo | None:
    """Return a WindowInfo enriched with Win32 ownership, process, visibility and class data."""
    if sys.platform != "win32":
        return None
    try:
        import win32gui
        hwnd = int(hwnd or win32gui.GetForegroundWindow() or 0)
        if not hwnd or not win32gui.IsWindow(hwnd):
            return None
        thread_id, pid = _pid_for(hwnd)
        root = int(win32gui.GetAncestor(hwnd, GA_ROOT) or hwnd)
        root_owner = int(win32gui.GetAncestor(hwnd, GA_ROOTOWNER) or root)
        owner = int(win32gui.GetWindow(hwnd, GW_OWNER) or 0) or None
        parent = int(win32gui.GetParent(hwnd) or 0) or None
        root_thread, root_pid = _pid_for(root_owner)
        active_hwnd, focused_hwnd = _thread_focus(thread_id)
        focused_pid = _pid_for(focused_hwnd)[1] if focused_hwnd else None
        related_hwnds = _related_top_level_hwnds(root_owner)
        title = str(win32gui.GetWindowText(hwnd) or "")
        class_name = str(win32gui.GetClassName(hwnd) or "")
        visible = bool(win32gui.IsWindowVisible(hwnd))
        enabled = bool(win32gui.IsWindowEnabled(hwnd))
        minimized = bool(win32gui.IsIconic(hwnd))
        try:
            from .coordinates import get_window_bounds
            state = get_window_bounds(hwnd)
            bounds = state.bounds if state else None
        except Exception:
            try:
                bounds = tuple(int(v) for v in win32gui.GetWindowRect(hwnd))
            except Exception:
                bounds = None
        dpi = None
        if bounds:
            try:
                from .capture import _monitor_dpi_scale
                dpi = float(_monitor_dpi_scale((bounds[0] + bounds[2]) // 2,
                                               (bounds[1] + bounds[3]) // 2))
            except Exception:
                dpi = None
        return WindowInfo(
            hwnd=hwnd, title=title, process=_proc_name(pid), bounds=bounds,
            dpi_scale=dpi, minimized=minimized, pid=pid, thread_id=thread_id,
            parent_hwnd=parent, root_hwnd=root, root_owner_hwnd=root_owner,
            owner_hwnd=owner, root_owner_pid=root_pid, class_name=class_name,
            visible=visible, enabled=enabled,
            foreground=(hwnd == int(foreground_hwnd)) if foreground_hwnd else None,
            foreground_hwnd=int(foreground_hwnd) if foreground_hwnd else None,
            active_hwnd=active_hwnd, focused_hwnd=focused_hwnd, focused_pid=focused_pid,
            related_hwnds=related_hwnds,
        )
    except Exception:
        return None


def foreground_snapshot() -> WindowInfo | None:
    if sys.platform != "win32":
        return None
    try:
        import win32gui
        hwnd = int(win32gui.GetForegroundWindow() or 0)
        return snapshot_window(hwnd, foreground_hwnd=hwnd)
    except Exception:
        return None


def same_window_family(first_hwnd: int | None, second_hwnd: int | None,
                       allowed_processes: set[str] | None = None) -> bool:
    """True only when both live HWNDs share GA_ROOTOWNER and that root belongs to the app.

    Exact HWND equality is accepted immediately. Family equality is intentionally stricter
    than same-process equality: unrelated windows in one process are not interchangeable.
    """
    if not first_hwnd or not second_hwnd:
        return False
    first_hwnd, second_hwnd = int(first_hwnd), int(second_hwnd)
    if first_hwnd == second_hwnd:
        return True
    if sys.platform != "win32":
        return False
    try:
        import win32gui
        import win32process
        import psutil
        if not win32gui.IsWindow(first_hwnd) or not win32gui.IsWindow(second_hwnd):
            return False
        root_a = int(win32gui.GetAncestor(first_hwnd, GA_ROOTOWNER) or 0)
        root_b = int(win32gui.GetAncestor(second_hwnd, GA_ROOTOWNER) or 0)
        if not root_a or root_a != root_b:
            return False
        _tid, root_pid = win32process.GetWindowThreadProcessId(root_a)
        root_name = ntpath.basename(psutil.Process(int(root_pid)).name()).lower()
        if allowed_processes:
            wanted = {ntpath.basename(str(p)).lower() for p in allowed_processes}
            wanted = {p[:-4] if p.endswith(".exe") else p for p in wanted}
            root_name = root_name[:-4] if root_name.endswith(".exe") else root_name
            if root_name not in wanted:
                return False
        # Both windows must still be visible. This does not weaken the executor's exact
        # foreground lock during a sequence of input events.
        return bool(win32gui.IsWindowVisible(first_hwnd) and win32gui.IsWindowVisible(second_hwnd))
    except Exception:
        return False


def state_status(window: WindowInfo | None) -> str:
    if window is None:
        return "unavailable"
    required = (window.hwnd, window.pid, window.root_owner_hwnd)
    return "available" if all(required) else "partial"
