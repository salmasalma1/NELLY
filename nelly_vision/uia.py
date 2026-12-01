"""Windows UI Automation provider for Hybrid Perception.

The provider is read-only: it enumerates accessibility controls and their metadata. It never
invokes controls, types, clicks, reads ValuePattern values, or accesses password contents.
UIA bounding rectangles are virtual-desktop physical pixels and are converted by Perceiver.
"""
from __future__ import annotations

import logging
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .geometry import Box

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UiaControl:
    bounds_desktop: Box
    name: str = ""
    control_type: str = ""
    automation_id: str | None = None
    class_name: str | None = None
    native_hwnd: int | None = None
    process_id: int | None = None
    enabled: bool | None = None
    offscreen: bool | None = None
    focusable: bool | None = None
    has_keyboard_focus: bool | None = None
    help_text: str | None = None
    access_key: str | None = None
    item_status: str | None = None
    framework_id: str | None = None
    is_control_element: bool | None = None
    is_content_element: bool | None = None
    is_password: bool = False
    runtime_id: str | None = None
    depth: int = 0


@dataclass
class UiaSnapshot:
    status: str = "not_attempted"  # not_attempted | available | empty | unavailable | error
    controls: list[UiaControl] = field(default_factory=list)
    elapsed_ms: float = 0.0
    error: str | None = None
    provider: str = "uiautomation"


def _read(control: Any, name: str, default=None):
    try:
        value = getattr(control, name)
        return value() if callable(value) else value
    except Exception:
        return default


def _text(value: Any, limit: int = 256) -> str:
    if value is None:
        return ""
    try:
        return str(value).strip()[:limit]
    except Exception:
        return ""


def _rect(value: Any) -> Box | None:
    if value is None:
        return None
    try:
        if isinstance(value, (tuple, list)) and len(value) >= 4:
            vals = tuple(float(x) for x in value[:4])
        else:
            vals = tuple(float(getattr(value, k)) for k in ("left", "top", "right", "bottom"))
        if not all(__import__("math").isfinite(v) for v in vals):
            return None
        x1, y1, x2, y2 = vals
        if x2 <= x1 or y2 <= y1:
            return None
        return (x1, y1, x2, y2)
    except Exception:
        return None


def _runtime_id(control: Any) -> str | None:
    raw = _read(control, "GetRuntimeId", None)
    if raw is None:
        raw = _read(control, "RuntimeId", None)
    try:
        values = [str(int(v)) for v in raw]
        return ".".join(values[:16]) if values else None
    except Exception:
        return _text(raw, 128) or None


def _control_type(raw: Any) -> str:
    value = _text(raw, 80)
    if value.endswith("Control"):
        value = value[:-7]
    return value.replace(" ", "").lower()


# UIA ControlType -> NELLY's action/element taxonomy.
_CONTROL_TYPES = {
    "button": ("button", True), "splitbutton": ("button", True),
    "edit": ("input", True), "document": ("input", True),
    "checkbox": ("checkbox", True), "radiobutton": ("checkbox", True),
    "combobox": ("input", True), "listitem": ("menu_item", True),
    "treeitem": ("menu_item", True), "menuitem": ("menu_item", True),
    "tabitem": ("tab", True), "hyperlink": ("link", True),
    "text": ("text", False), "image": ("image", False),
    "slider": ("other", True), "spinner": ("input", True),
    "progressbar": ("other", False), "separator": ("other", False),
    "pane": ("other", False), "group": ("other", False),
    "window": ("other", False), "toolbar": ("other", False),
    "menu": ("other", False), "list": ("other", False),
    "tab": ("other", False), "header": ("other", False),
    "statusbar": ("other", False), "titlebar": ("other", False),
}


def to_element_type(control_type: str):
    from contracts.perception import ElementType
    kind, _clickable = _CONTROL_TYPES.get(control_type, ("other", False))
    return ElementType(kind)


def is_interactive_control(control_type: str) -> bool:
    return bool(_CONTROL_TYPES.get(control_type, ("other", False))[1])


class WindowsUiaProvider:
    """Bounded BFS over the foreground HWND's UIA subtree.

    The root handle is supplied by Win32 capture, not guessed from a desktop-wide search.
    `max_nodes` and `max_depth` prevent pathological providers from flooding the observation.
    """

    def __init__(self, *, max_nodes: int = 450, max_depth: int = 9,
                 search_timeout_s: float = 2.0, include_text: bool = True):
        self.max_nodes = max(20, int(max_nodes))
        self.max_depth = max(1, int(max_depth))
        self.search_timeout_s = max(0.2, float(search_timeout_s))
        self.include_text = bool(include_text)

    def read(self, hwnd: int | None, *, expected_root_owner: int | None = None) -> UiaSnapshot:
        started = time.perf_counter()
        if sys.platform != "win32":
            return UiaSnapshot(status="unavailable", elapsed_ms=0.0,
                               error="UI Automation is available only on Windows")
        if not hwnd or int(hwnd) <= 0:
            return UiaSnapshot(status="unavailable", error="foreground HWND is missing")
        try:
            import uiautomation as auto
        except Exception as exc:
            return UiaSnapshot(status="unavailable", elapsed_ms=(time.perf_counter()-started)*1000,
                               error=f"uiautomation import failed: {type(exc).__name__}: {exc}")
        try:
            setter = getattr(auto, "SetGlobalSearchTimeout", None)
            if callable(setter):
                setter(self.search_timeout_s)
            root = auto.ControlFromHandle(int(hwnd))
            if root is None:
                return UiaSnapshot(status="empty", elapsed_ms=(time.perf_counter()-started)*1000,
                                   error="UIA returned no root control for foreground HWND")
            queue = deque([(root, 0)])
            seen: set[str] = set()
            controls: list[UiaControl] = []
            visited = 0
            deadline = started + self.search_timeout_s
            timed_out = False
            while queue and visited < self.max_nodes:
                if time.perf_counter() >= deadline:
                    timed_out = True
                    break
                control, depth = queue.popleft()
                visited += 1
                runtime_id = _runtime_id(control)
                if runtime_id and runtime_id in seen:
                    continue
                if runtime_id:
                    seen.add(runtime_id)

                # Property calls are isolated: providers sometimes throw for one bad property.
                ctype = _control_type(_read(control, "ControlTypeName", ""))
                name = _text(_read(control, "Name", ""))
                automation_id = _text(_read(control, "AutomationId", ""), 256) or None
                class_name = _text(_read(control, "ClassName", ""), 128) or None
                bounds = _rect(_read(control, "BoundingRectangle", None))
                enabled_raw = _read(control, "IsEnabled", None)
                offscreen_raw = _read(control, "IsOffscreen", None)
                focusable_raw = _read(control, "IsKeyboardFocusable", None)
                has_focus_raw = _read(control, "HasKeyboardFocus", None)
                help_text = _text(_read(control, "HelpText", ""), 256) or None
                access_key = _text(_read(control, "AccessKey", ""), 128) or None
                item_status = _text(_read(control, "ItemStatus", ""), 128) or None
                framework_id = _text(_read(control, "FrameworkId", ""), 80) or None
                is_control_raw = _read(control, "IsControlElement", None)
                is_content_raw = _read(control, "IsContentElement", None)
                password = bool(_read(control, "IsPassword", False))
                native_hwnd = _read(control, "NativeWindowHandle", None)
                process_id = _read(control, "ProcessId", None)
                try:
                    native_hwnd = int(native_hwnd) if native_hwnd else None
                except Exception:
                    native_hwnd = None
                try:
                    process_id = int(process_id) if process_id else None
                except Exception:
                    process_id = None

                # Never retain a password field's UIA Name; never read its ValuePattern value.
                if password:
                    name = ""
                is_offscreen = bool(offscreen_raw) if offscreen_raw is not None else None
                if bounds and not is_offscreen and (self.include_text or ctype != "text"):
                    if name or is_interactive_control(ctype):
                        # If the provider exposes a native HWND, make sure it remains inside
                        # the observed application's root-owner family. Zero HWND is common.
                        if native_hwnd and expected_root_owner:
                            try:
                                import win32gui
                                candidate_root = int(win32gui.GetAncestor(native_hwnd, 3) or 0)
                                if candidate_root and candidate_root != int(expected_root_owner):
                                    bounds = None
                            except Exception:
                                pass
                        if bounds:
                            controls.append(UiaControl(
                                bounds_desktop=bounds, name=name, control_type=ctype,
                                automation_id=automation_id, class_name=class_name,
                                native_hwnd=native_hwnd, process_id=process_id,
                                enabled=bool(enabled_raw) if enabled_raw is not None else None,
                                offscreen=is_offscreen,
                                focusable=bool(focusable_raw) if focusable_raw is not None else None,
                                has_keyboard_focus=bool(has_focus_raw) if has_focus_raw is not None else None,
                                help_text=help_text, access_key=access_key, item_status=item_status,
                                framework_id=framework_id,
                                is_control_element=bool(is_control_raw) if is_control_raw is not None else None,
                                is_content_element=bool(is_content_raw) if is_content_raw is not None else None,
                                is_password=password, runtime_id=runtime_id, depth=depth,
                            ))
                if depth < self.max_depth:
                    try:
                        children = control.GetChildren() or []
                    except Exception:
                        children = []
                    for child in children:
                        queue.append((child, depth + 1))
            elapsed = (time.perf_counter() - started) * 1000
            status = "available" if controls else "empty"
            warning = None
            if timed_out:
                warning = f"UIA traversal reached its {self.search_timeout_s:.2f}s deadline; returned a partial snapshot"
            elif queue:
                warning = f"UIA traversal capped at {self.max_nodes} nodes / depth {self.max_depth}"
            return UiaSnapshot(status=status, controls=controls, elapsed_ms=elapsed,
                               error=warning, provider="uiautomation")
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000
            log.debug("UIA snapshot failed", exc_info=True)
            return UiaSnapshot(status="error", elapsed_ms=elapsed,
                               error=f"{type(exc).__name__}: {str(exc)[:240]}")
