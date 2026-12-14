# Adapted from the vision and execution code, with its authors' permission. All changes are marked CHANGED(orchestrator).
"""The desktop executor: the only code that moves the mouse or presses keys.

Safety rules, in order, before any input:
1. the stop token is checked before every input event, and release_all() lets go of every held key / button;
2. focus guard: keyboard and mouse go only to the step's app (by process name). If another window is in front, the
   executor brings the app forward and checks again; it never types into a protected window (Claude, terminals);
3. pointer targets: the observation must show that same app, and the vision package's CoordinateManager.resolve_target_point()
   turns the element into a checked physical point (stale / moved / resized / off-screen -> 'blocked');
4. PyAutoGUI's fail-safe stays on: moving the mouse into a screen corner aborts the action.
"""
from __future__ import annotations

import os  # CHANGED(orchestrator): read NELLY_LIVE_INPUT / NELLY_DRY_RUN for the dry-run default
import threading
import time
from typing import Any, Protocol

from . import apps  # CHANGED(orchestrator): local shim execution/desktop/apps.py instead of the parent package
from contracts import ActionResult, ToolCall  # CHANGED(orchestrator): the installed contracts package, not ..contracts
from .vision_path import ensure_vision_on_path  # CHANGED(orchestrator): local no-op shim (the vision package is on the path via .pth)

POINTER = {"click_element": "left", "double_click_element": "double", "right_click_element": "right",
           "triple_click_element": "triple"}
KEY_MAP = {"win": "winleft"}
FOCUS_CODES = ("focus_guard", "focus_changed")  # CHANGED(orchestrator): reported as wrong_window, the orchestrator's reject code


def live_requested() -> bool:  # CHANGED(orchestrator): real input only when NELLY_LIVE_INPUT=1 (and NELLY_DRY_RUN not set)
    on = lambda k: os.getenv(k, "").strip().lower() in ("1", "true", "yes")  # noqa: E731
    return on("NELLY_LIVE_INPUT") and not on("NELLY_DRY_RUN")


class Blocked(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code


class Windows(Protocol):
    def foreground(self) -> dict[str, Any] | None: ...              # {"hwnd", "process", "title"}
    def windows_of(self, processes: frozenset[str]) -> list[int]: ...
    def activate(self, hwnd: int) -> bool: ...
    def launch(self, target: str, args: str = "") -> None: ...


class Input(Protocol):
    def click(self, point: Any, kind: str) -> tuple[int, int]: ...
    def write(self, text: str) -> None: ...                 # any Unicode text, whatever the keyboard layout
    def hotkey(self, keys: list[str]) -> None: ...          # virtual keys: Ctrl+S is Ctrl+S on every layout
    def scroll(self, direction: str, amount: int, point: Any | None) -> None: ...
    def release_all(self) -> None: ...


class DesktopExecutor:
    def __init__(self, *, windows: Windows | None = None, inputs: Input | None = None, coords: Any = None,
                 launch_timeout_s: float = 8.0, poll_s: float = 0.2, launch_settle_s: float = 1.0,
                 focus_settle_s: float = 0.3, sleep=time.sleep,
                 fake_backends_live: bool = False):  # CHANGED(orchestrator): test-only opt-in, see self._fakes_live
        # CHANGED(orchestrator): tests may run the input logic on injected FAKE backends without NELLY_LIVE_INPUT;
        # the opt-in is ignored unless BOTH backends are injected, so the real backends always need NELLY_LIVE_INPUT=1.
        self._fakes_live = bool(fake_backends_live and windows is not None and inputs is not None)
        self.windows = windows or Win32Windows()
        self.inputs = inputs or PyAutoGuiInput()
        self.coords = coords
        self.launch_timeout_s, self.poll_s, self.sleep = launch_timeout_s, poll_s, sleep
        self.launch_settle_s, self.focus_settle_s = launch_settle_s, focus_settle_s
        self.log: list[dict[str, Any]] = []
        self._locked: int | None = None          # hwnd that must stay in front while this action sends input
        self._launched: dict[str, float] = {}    # app -> when this executor last launched it

    # ------------------------------------------------------------------ port
    def execute(self, call: ToolCall, *, observation: dict[str, Any] | None, stop: threading.Event,
                app: str | None = None) -> ActionResult:
        before = observation.get("screenshot_id") if observation else None
        base = dict(call_id=call.call_id, tool=call.tool, before_id=before, target_element_id=call.target_element_id)
        point = None
        sent, done = False, False  # CHANGED(orchestrator): input may have been sent / finished normally (see finally)
        try:
            self._check_stop(stop)
            if call.tool != "wait" and not self._live():  # CHANGED(orchestrator): dry run by default, nothing is sent
                raise Blocked("dry_run", "real input is off: set NELLY_LIVE_INPUT=1 to act (nothing was sent)")
            if call.tool == "open_app":
                note = self._open_app(call.args["name"], stop)
                # A newly launched app may need a short settle period. Existing foreground or
                # re-activated windows are already ready; do not pay the launch delay again.
                if note.startswith("launched"):
                    self._wait(self.launch_settle_s, stop)
                self.log.append({"tool": call.tool, "note": note})
                return ActionResult(status="ok", **base)
            if call.tool == "wait":
                self._wait(float(call.args["seconds"]), stop)
                return ActionResult(status="ok", **base)
            if not app:  # CHANGED(orchestrator): no application -> refuse (was: any unprotected window in front got the input)
                raise Blocked("no_application", f"{call.tool} needs an application; none was given")
            if not apps.processes_for(app):  # CHANGED(orchestrator): unknown application -> refuse (same hole as no app)
                raise Blocked("unknown_app", f"{app!r} is not a known application ({', '.join(apps.PROCESSES)})")
            if call.args.get("_nelly_restricted_mock_live"):
                # Do not let the ordinary focus recovery redirect input after a user focus change.
                # The bridge already validated ownership; repeat the foreground check at the final
                # executor boundary immediately before resolving/focusing the target.
                seen = (observation or {}).get("window") or {}
                from execution import notepad_scope
                scoped, why, _kind = notepad_scope.verify_window(
                    str(call.args.get("_nelly_session_id") or ""), seen)
                if not scoped:
                    raise Blocked("focus_changed", f"restricted Notepad scope changed: {why}")
                fg = self.windows.foreground()
                if not seen.get("hwnd") or not fg or int(fg.get("hwnd") or 0) != int(seen["hwnd"]):
                    raise Blocked("focus_changed", "restricted Notepad target lost foreground; refusing to redirect input")
            point = None
            self._focus(app, observation, pointer=call.target_element_id is not None,
                        restricted=bool(call.args.get("_nelly_restricted_mock_live")))
            if call.target_element_id is not None:
                point = self._resolve(observation, call.target_element_id)
            self._check_stop(stop)
            self._still_in_front()
            if call.args.get("_nelly_restricted_mock_live"):
                from execution import notepad_scope
                scoped, why, _kind = notepad_scope.verify_window(
                    str(call.args.get("_nelly_session_id") or ""), (observation or {}).get("window"))
                if not scoped:
                    raise Blocked("focus_changed", f"restricted Notepad scope changed before input: {why}")
            sent = True  # CHANGED(orchestrator)
            self._act(call, point, stop)
            done = True  # CHANGED(orchestrator)
            self.log.append({"tool": call.tool, "app": app, "point": point.xy if point else None})
            return ActionResult(status="ok", screen_point=point.xy if point else None, **base)
        except Blocked as exc:
            if exc.code in FOCUS_CODES:  # CHANGED(orchestrator): report as wrong_window; the original code stays in the detail
                return ActionResult(status="blocked", error=f"wrong_window: {exc}", **base)
            return ActionResult(status="blocked", error=str(exc), **base)
        except Stopped:
            self.release_all()
            return ActionResult(status="skipped", error="stopped by the user", **base)
        except Exception as exc:  # CHANGED(orchestrator): catch everything, an executor must never raise into the caller
            if type(exc).__name__ == "FailSafeException":  # pyautogui corner fail-safe: the user stopped it
                return ActionResult(status="skipped", error="stopped by the user (mouse moved to a screen corner)",
                                    **base)
            return ActionResult(status="error", error=f"{type(exc).__name__}: {exc}", **base)
        finally:
            if sent and not done:  # CHANGED(orchestrator): input was interrupted, Ctrl/Shift/Alt/Win may still be held
                self._release_modifiers()

    def _live(self) -> bool:  # CHANGED(orchestrator): NELLY_LIVE_INPUT=1, or the test-only opt-in with fake backends
        return live_requested() or self._fakes_live

    def _release_modifiers(self) -> None:  # CHANGED(orchestrator): key-ups for Ctrl/Shift/Alt/Win only, never raises
        try:
            release = getattr(self.inputs, "release_modifiers", None)
            (release or self.inputs.release_all)()
        except Exception:
            pass

    def release_all(self) -> None:
        self.inputs.release_all()

    # ------------------------------------------------------------------ steps
    def _check_stop(self, stop: threading.Event) -> None:
        if stop.is_set():
            raise Stopped()

    def _wait(self, seconds: float, stop: threading.Event) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check_stop(stop)
            self.sleep(min(0.1, max(0.0, end - time.monotonic())))

    def _open_app(self, name: str, stop: threading.Event) -> str:
        key = apps.app_key(name)
        if key is None:
            raise Blocked("unknown_app", f"{name!r} is not an in-scope app (see knowledge/apps.py)")

        procs = apps.processes_for(key)  # CHANGED(orchestrator): the three local apps plus the shared app catalog
        existing = self.windows.windows_of(procs)
        now = time.monotonic()
        fg = self.windows.foreground()

        # Idempotent open: if the requested app is already foreground, do not launch a duplicate.
        if fg and str(fg.get("process") or "").lower() in procs:
            self._launched[key] = now
            return "already in front"

        # Prefer an existing window regardless of when this executor was created. The old code
        # only did this for windows launched in the previous 60 seconds, then could start a
        # second Notepad process and wait the full launch timeout before trying the old window.
        if existing:
            self._check_stop(stop)
            for hwnd in existing:
                if self.windows.activate(hwnd):
                    self._launched[key] = time.monotonic()
                    return "existing window brought to front"
            raise Blocked("focus_guard", f"{key} is already open but Windows would not bring its window to the front; refusing to launch a duplicate")

        if key in apps.LAUNCH:
            self.windows.launch(apps.LAUNCH[key], apps.LAUNCH_ARGS.get(key, ""))
        else:  # CHANGED(orchestrator): catalog apps start through their fixed catalog launch methods
            from knowledge.apps import launch as _catalog_launch
            ok, how = _catalog_launch(key)
            if not ok:
                raise Blocked("app_not_installed", f"{key}: {how}")
        self._launched[key] = time.monotonic()
        deadline = time.monotonic() + self.launch_timeout_s
        while time.monotonic() < deadline:
            self._check_stop(stop)
            fg = self.windows.foreground()
            if fg and str(fg.get("process") or "").lower() in procs:
                return "launched and in front"
            new = self.windows.windows_of(procs)
            if new and any(self.windows.activate(hwnd) for hwnd in new):
                return "launched, brought to front"
            self.sleep(self.poll_s)

        # Do not launch a second copy on timeout. If the newly started app did create a window,
        # make one final activation attempt before refusing.
        for hwnd in self.windows.windows_of(procs):
            self._check_stop(stop)
            if self.windows.activate(hwnd):
                return "launched, existing window brought to front"
        raise Blocked("focus_guard", f"{key} did not come to the front within {self.launch_timeout_s:.0f} s")

    def _focus(self, app: str | None, observation: dict[str, Any] | None, *, pointer: bool,
               restricted: bool = False) -> None:
        """Require the foreground top-level window to match the window that was observed.

        Same-process windows are not interchangeable. Owned system dialogs are accepted only
        when Win32 proves they share the same root-owner window with the observed window.
        """
        procs = apps.processes_for(app)
        self._locked = None
        if not procs:
            raise Blocked("unknown_app", f"{app!r} has no trusted process mapping")
        fg = self.windows.foreground()
        if not fg:
            raise Blocked("focus_guard", "no foreground window")
        fg_proc = str(fg.get("process") or "").strip().lower()
        seen = (observation or {}).get("window") or {}
        seen_proc = str(seen.get("process") or "").strip().lower()
        seen_hwnd = seen.get("hwnd")
        if restricted and (not seen_hwnd or int(fg.get("hwnd") or 0) != int(seen_hwnd)):
            raise Blocked("focus_changed", "restricted Notepad focus changed; refusing executor focus recovery")
        if seen_proc not in procs and not _hwnd_owner_process_matches(int(seen_hwnd or 0), procs):
            raise Blocked("focus_changed", f"the observation belongs to {seen_proc or 'an unknown process'}, not {app} or its owned dialog")
        if not seen_hwnd:
            raise Blocked("focus_changed", "the observation has no window handle; re-read before input")

        if fg_proc not in procs and not _hwnd_owner_process_matches(int(fg.get("hwnd") or 0), procs):
            # We may bring the app forward, but the old screenshot is no longer a safe basis
            # for input. Force a fresh observation instead of typing/clicking immediately.
            windows = self.windows.windows_of(procs)
            # Prefer the observed window itself: activating a sibling window of the same app would pass
            # the foreground check below while the target point stays covered by yet another window.
            try:
                seen_first = int(seen_hwnd)
                windows = [seen_first] + [h for h in windows if int(h) != seen_first]
            except (TypeError, ValueError):
                pass
            if not any(self.windows.activate(hwnd) for hwnd in windows):
                raise Blocked("focus_guard", f"{app} is not open or cannot be brought to the front")
            self.sleep(self.focus_settle_s)
            fg = self.windows.foreground()
            fg_proc = str((fg or {}).get("process") or "").strip().lower()
            if not fg or fg_proc not in procs:
                raise Blocked("focus_guard", f"{app} did not stay in front")
            # CHANGED(orchestrator): an approval prompt in the terminal takes the focus after the screen was read. If the
            # screen WAS read from this very window (same hwnd) and it is in front again, nothing moved: go on.
            # Only when the elements came from another window do we ask for a fresh look.
            if fg.get("hwnd") is None or int(fg["hwnd"]) != int(seen_hwnd):
                raise Blocked("focus_changed", f"{app} was brought to the front; re-read the screen before input")

        foreground_hwnd = fg.get("hwnd")
        if foreground_hwnd is None:
            raise Blocked("focus_changed", "foreground window has no handle")
        if int(seen_hwnd) != int(foreground_hwnd) and not _same_window_context(
                int(seen_hwnd), int(foreground_hwnd), procs,
                related_hwnds=seen.get("related_hwnds"),
                active_hwnd=seen.get("active_hwnd"),
                captured_foreground=seen.get("foreground")):
            raise Blocked("focus_changed", "the foreground HWND is outside the observed Win32 root-owner family; re-read before input")
        if fg_proc in apps.PROTECTED_PROCESSES:
            raise Blocked("focus_guard", f"{fg_proc} is protected")
        self._locked = int(foreground_hwnd)

    def _still_in_front(self) -> None:
        """Right before each batch of input: the user (or a pop-up) may have moved the focus since the guard."""
        if self._locked is None:
            return
        fg = self.windows.foreground()
        if fg is None or fg["hwnd"] != self._locked:
            raise Blocked("focus_changed", "the foreground window changed while the action was running")

    def _resolve(self, observation: dict[str, Any] | None, element_id: str):
        if observation is None:
            raise Blocked("no_target", "no observation to resolve the element in")
        ensure_vision_on_path()
        from contracts import ScreenObservation
        if self.coords is None:
            from nelly_vision.coordinates import CoordinateManager
            self.coords = CoordinateManager()
        try:
            return self.coords.resolve_target_point(ScreenObservation.model_validate(observation), element_id)
        except Exception as exc:          # The desktop executor's TargetRejected carries a code: stale, window_resized, off_screen...
            code = getattr(exc, "code", None)
            if code:
                detail = str(exc)
                if detail.startswith(f"{code}: "):  # CHANGED(orchestrator): TargetRejected's text already starts with the code
                    detail = detail[len(code) + 2:]  # CHANGED(orchestrator): so it is not repeated ("stale: stale: ...")
                raise Blocked(code, detail) from None
            raise

    def _act(self, call: ToolCall, point, stop: threading.Event) -> None:
        args = call.args
        self._still_in_front()
        if call.tool == "copy_element_text":
            # Empty the clipboard first, so an old clipboard text can never pass the copy check as if just copied.
            getattr(self.inputs, "clear_clipboard", lambda: None)()
            self.inputs.click(point, "triple")                 # select the element's line
            self.sleep(0.15)
            self._still_in_front()
            self.inputs.hotkey(["ctrl", "c"])
            self.sleep(0.2)                                    # let the app put it on the clipboard
        elif call.tool in POINTER:
            self.inputs.click(point, POINTER[call.tool])
        elif call.tool == "type_text":
            if point is not None:
                self.inputs.click(point, "left")
            if args.get("clear_first"):
                self._still_in_front()
                self.inputs.hotkey(["ctrl", "a"])
            text = args["text"]
            for i in range(0, len(text), 200):             # chunks: stop and focus are re-checked inside long text
                self._check_stop(stop)
                self._still_in_front()
                self.inputs.write(text[i:i + 200])
        elif call.tool == "press_keys":
            self.inputs.hotkey([KEY_MAP.get(k, k) for k in args["keys"]])
        elif call.tool == "scroll":
            self.inputs.scroll(args["direction"], int(args.get("amount", 3)), point)
        else:
            raise Blocked("unsupported_tool", f"{call.tool} has no desktop implementation")


class Stopped(Exception):
    pass


# ---------------------------------------------------------------------- real backends
class Win32Windows:
    def __init__(self):
        ensure_vision_on_path()
        from nelly_vision.capture import set_dpi_awareness
        set_dpi_awareness()

    def foreground(self) -> dict[str, Any] | None:
        from nelly_vision.capture import foreground_window
        w = foreground_window()
        return {"hwnd": w.hwnd, "process": w.process or "", "title": w.title} if w else None

    def windows_of(self, processes: frozenset[str]) -> list[int]:
        import psutil
        import win32gui
        import win32process
        found: list[int] = []

        def visit(hwnd, _):
            if not (win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd)):
                return True
            try:
                name = psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1]).name().lower()
            except Exception:
                return True
            if name in processes:
                found.append(hwnd)
            return True

        win32gui.EnumWindows(visit, None)
        return found

    def activate(self, hwnd: int) -> bool:
        # CHANGED(orchestrator): docstring updated, the Alt-tap fallback is removed (see below)
        """Bring a window forward from a background process: attach to the foreground thread's input, then
        SetForegroundWindow. No key is sent; returns False when Windows does not let the window come forward."""
        import win32api
        import win32con
        import win32gui
        import win32process
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            fg = win32gui.GetForegroundWindow()
            if fg == hwnd:
                return True
            me, them = win32api.GetCurrentThreadId(), win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
            attached = bool(them) and them != me and _attach(me, them, True)
            try:
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    _attach(me, them, False)
        except Exception:
            pass
        time.sleep(0.15)
        # CHANGED(orchestrator): removed the Alt key-tap fallback (keybd_event 0x12): that Alt went to whatever window was in
        # front. If AttachThreadInput + SetForegroundWindow did not work, report False and the focus guard refuses.
        return win32gui.GetForegroundWindow() == hwnd

    def launch(self, target: str, args: str = "") -> None:
        import os
        if args:
            os.startfile(target, arguments=args)            # ShellExecute with arguments (Python >= 3.10)
        else:
            os.startfile(target)                            # ShellExecute: App Paths names and URIs


def _open_clipboard(cb, tries: int = 5) -> bool:
    for _ in range(tries):                                  # another app may hold it for a moment
        try:
            cb.OpenClipboard()
            return True
        except Exception:
            time.sleep(0.05)
    return False


def _attach(me: int, them: int, on: bool) -> bool:
    import ctypes
    return bool(ctypes.windll.user32.AttachThreadInput(me, them, on))


VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "winleft": 0x5B, "win": 0x5B, "enter": 0x0D, "tab": 0x09,
      "esc": 0x1B, "backspace": 0x08, "delete": 0x2E, "space": 0x20, "up": 0x26, "down": 0x28, "left": 0x25,
      "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      **{f"f{i}": 0x6F + i for i in range(1, 13)},
      **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}
EXTENDED = {0x2E, 0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x5B}


class SendInputKeyboard:
    """Keyboard through Win32 SendInput. PyAutoGUI maps characters through the *active* layout and silently drops
    what that layout cannot produce: with Arabic (0x401) active, 'Hello NELLY' arrived as one space and the 's' of
    Ctrl+Shift+S vanished. Text goes as Unicode characters, chords as virtual keys: both work on any layout."""

    def __init__(self, delay_s: float = 0.025, hold_s: float = 0.006):
        # Measured on Windows 11 Notepad: a 4 ms burst turned "Hello NELLY" into "Hello LLLLY" (late VK_PACKET
        # handling); one key-down / key-up pair per character with these gaps types it exactly.
        self.hold_s = hold_s
        import ctypes
        from ctypes import wintypes
        ulong_ptr = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class UNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", UNION)]

        self.ctypes, self.INPUT, self.KEYBDINPUT, self.UNION = ctypes, INPUT, KEYBDINPUT, UNION
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.delay_s = delay_s

    def _key(self, vk: int = 0, scan: int = 0, flags: int = 0):
        return self.INPUT(type=1, u=self.UNION(ki=self.KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))

    def _send(self, *events) -> None:
        arr = (self.INPUT * len(events))(*events)
        if self.user32.SendInput(len(events), arr, self.ctypes.sizeof(self.INPUT)) != len(events):
            raise OSError(f"SendInput was blocked (error {self.ctypes.get_last_error()}): is the target elevated?")

    def type(self, text: str) -> None:
        """Slow path, used when the clipboard cannot be borrowed. Notepad garbles keys queued while it is busy
        (right after a space it checks the previous word), so pause longer at word boundaries."""
        UNICODE, UP = 0x0004, 0x0002
        for ch in text:
            if ch == "\n":
                self.chord(["enter"])
                continue
            data = ch.encode("utf-16-le")
            units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]   # 2 beyond the BMP
            self._send(*[self._key(scan=u, flags=UNICODE) for u in units])
            time.sleep(self.hold_s)
            self._send(*[self._key(scan=u, flags=UNICODE | UP) for u in units])
            time.sleep(self.delay_s * (6 if not ch.isalnum() else 1))

    def chord(self, keys: list[str]) -> None:
        """Send a bounded key chord; always release modifiers if SendInput is interrupted."""
        UP, EXT = 0x0002, 0x0001
        if not isinstance(keys, list) or not keys or len(keys) > 4:
            raise ValueError("a key chord must contain between one and four keys")
        try:
            codes = [VK[k] for k in keys]
        except KeyError as exc:
            raise ValueError(f"unsupported key in chord: {exc.args[0]!r}") from None
        down = [self._key(vk=c, flags=EXT if c in EXTENDED else 0) for c in codes]
        up = [self._key(vk=c, flags=UP | (EXT if c in EXTENDED else 0)) for c in reversed(codes)]
        completed = False
        try:
            self._send(*down)
            time.sleep(0.03)
            self._send(*up)
            completed = True
            time.sleep(0.05)
        finally:
            if not completed:
                try:
                    self._send(*up)
                except Exception:
                    pass
                try:
                    self.release_modifiers()
                except Exception:
                    pass

    def release_modifiers(self) -> None:
        self._send(*[self._key(vk=VK[k], flags=0x0002 | (0x0001 if VK[k] in EXTENDED else 0))
                     for k in ("ctrl", "alt", "shift", "winleft")])


class PyAutoGuiInput:
    """Mouse through PyAutoGUI after SetCursorPos on a checked point; keyboard through SendInputKeyboard."""

    def __init__(self):
        ensure_vision_on_path()
        from nelly_vision.coordinates import ensure_physical_input
        ensure_physical_input()                             # per-monitor DPI aware BEFORE pyautogui is imported
        import pyautogui
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.05
        self.gui = pyautogui
        self.keys = SendInputKeyboard()

    def click(self, point, kind: str) -> tuple[int, int]:
        from nelly_vision.coordinates import move_cursor
        xy = move_cursor(point)                             # SetCursorPos on the checked physical point
        self.gui.failSafeCheck()
        {"left": self.gui.click, "double": self.gui.doubleClick, "right": self.gui.rightClick,
         "triple": self.gui.tripleClick}[kind]()
        return xy

    def write(self, text: str) -> None:
        self.gui.failSafeCheck()                            # mouse in a corner still aborts typing
        if not self._paste(text):
            self.keys.type(text)

    def _paste(self, text: str) -> bool:
        """Paste quickly while restoring every supported text format even if input is interrupted."""
        import win32clipboard as cb
        text_formats = {cb.CF_UNICODETEXT, cb.CF_TEXT, cb.CF_OEMTEXT, cb.CF_LOCALE}
        if not _open_clipboard(cb):
            return False
        old_data = {}
        try:
            formats, fmt = [], 0
            while True:
                fmt = cb.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                formats.append(fmt)
            if any(fmt not in text_formats for fmt in formats):
                return False
            for fmt in formats:
                try:
                    old_data[fmt] = cb.GetClipboardData(fmt)
                except Exception:
                    return False
            cb.EmptyClipboard()
            try:
                cb.SetClipboardData(cb.CF_UNICODETEXT, text)
                try:
                    marker = cb.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")
                    cb.SetClipboardData(marker, b"\0")
                except Exception:
                    pass
            except Exception:
                # If writing our temporary payload fails after EmptyClipboard, restore the
                # original formats while the clipboard is still open, then fall back to keys.
                try:
                    cb.EmptyClipboard()
                    for old_fmt, old_value in old_data.items():
                        cb.SetClipboardData(old_fmt, old_value)
                except Exception:
                    pass
                return False
        finally:
            cb.CloseClipboard()

        restore_error = None
        try:
            self.keys.chord(["ctrl", "v"])
            time.sleep(0.3)
        finally:
            if _open_clipboard(cb):
                try:
                    cb.EmptyClipboard()
                    for fmt, value in old_data.items():
                        cb.SetClipboardData(fmt, value)
                except Exception as exc:  # clipboard restoration should be visible, not silent
                    restore_error = exc
                finally:
                    cb.CloseClipboard()
            else:
                restore_error = RuntimeError("could not reopen the clipboard to restore its previous contents")
        if restore_error is not None:
            print(f"[input] warning: clipboard restoration failed: {type(restore_error).__name__}")
        return True

    def hotkey(self, keys: list[str]) -> None:
        self.gui.failSafeCheck()
        self.keys.chord(keys)

    def clear_clipboard(self) -> None:
        import win32clipboard as cb
        if _open_clipboard(cb):
            try:
                cb.EmptyClipboard()
            finally:
                cb.CloseClipboard()

    def scroll(self, direction: str, amount: int, point) -> None:
        if point is not None:
            from nelly_vision.coordinates import move_cursor
            move_cursor(point)
        clicks = amount * 120                               # one wheel notch is 120 units on Windows
        if direction in ("up", "down"):
            self.gui.scroll(clicks if direction == "up" else -clicks)
        else:
            self.gui.hscroll(clicks if direction == "right" else -clicks)

    def release_modifiers(self) -> None:  # CHANGED(orchestrator): Ctrl/Shift/Alt/Win key-ups only, no mouse events
        self.keys.release_modifiers()

    def release_all(self) -> None:
        try:
            self.keys.release_modifiers()
        except Exception:
            pass
        for button in ("left", "right", "middle"):
            try:
                self.gui.mouseUp(button=button)
            except Exception:
                pass

def _hwnd_owner_process_matches(hwnd: int, processes) -> bool:
    """Check the root-owner process for a brokered/owned system dialog."""
    try:
        if not hwnd:
            return False
        import psutil
        import win32gui
        import win32process
        root_owner = win32gui.GetAncestor(int(hwnd), 3)  # GA_ROOTOWNER
        if not root_owner:
            return False
        pid = win32process.GetWindowThreadProcessId(root_owner)[1]
        import ntpath
        name = ntpath.basename(psutil.Process(pid).name()).strip().lower()
        if name.endswith(".exe"):
            name = name[:-4]
        wanted = {str(item).strip().lower()[:-4] if str(item).strip().lower().endswith(".exe")
                  else str(item).strip().lower() for item in processes}
        return name in wanted
    except Exception:
        return False

def _same_window_context(observed_hwnd: int, foreground_hwnd: int, processes=None, *,
                         related_hwnds=None, active_hwnd=None, captured_foreground=None) -> bool:
    """Allow the same HWND, or a dialog already visible and active in the captured app state.

    A newly opened dialog after the screenshot is NOT safe to inherit the old target: it was not
    part of the observed UI. For a differing HWND, require all three proofs: same Win32
    GA_ROOTOWNER/process family, the dialog was enumerated as related at capture time, and it
    was already the active window at capture time. `_still_in_front()` then keeps the exact HWND
    locked through every subsequent input batch.
    """
    if not observed_hwnd or not foreground_hwnd:
        return False
    if int(observed_hwnd) == int(foreground_hwnd):
        return True
    related = {int(v) for v in (related_hwnds or ()) if v}
    if (captured_foreground is not True or int(foreground_hwnd) not in related
            or int(active_hwnd or 0) != int(foreground_hwnd)):
        return False
    try:
        from nelly_vision.win32_state import same_window_family
        return bool(same_window_family(int(observed_hwnd), int(foreground_hwnd),
                                       allowed_processes=set(processes or ())))
    except Exception:
        return False
