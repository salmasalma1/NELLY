"""#43: after an approval prompt took the focus, the desktop executor brings the app back to the front.
If the window the screen was read from (same HWND) is in front again, nothing moved: the step goes on.
A different window of the same app needs a fresh read (focus_changed); an app that does not stay in front is
refused (focus_guard). Never moves the mouse or types: FAKE window / input backends only record calls.
Needs the vision package; without it the script reports SKIP (counted by tests/run_all.py), not FAIL."""
import importlib.util
import os
import sys
import threading


def _missing_vision():
    """The first of the vision packages that cannot be imported here, or None. Looks only, imports nothing."""
    for name in ("contracts", "nelly_vision"):
        try:
            if importlib.util.find_spec(name) is None:
                return name
        except (ImportError, ValueError):
            return name
    return None


if _missing_vision():
    print(f"SKIP test_focus_same_window.py: the vision package ({_missing_vision()}) is not installed")
    sys.exit(0)

os.environ.pop("NELLY_LIVE_INPUT", None)
os.environ["NELLY_DRY_RUN"] = "1"
sys.path.insert(0, ".")

import execution.desktop.executor_desktop as D                      # noqa: E402
from contracts import ToolCall                                     # noqa: E402

# Fake handles must never be looked up in the real Win32 window list.
D._hwnd_owner_process_matches = lambda hwnd, processes: False

TERMINAL = {"hwnd": 900, "process": "windowsterminal.exe", "title": "approval prompt"}
SEEN = 7                                                            # the Notepad window the screen was read from


class FakeWindows:
    """The terminal (approval prompt) is in front; activate() puts `comes_back` in front, or nothing."""
    def __init__(self, comes_back):
        self.fg, self.comes_back, self.activated = dict(TERMINAL), comes_back, []

    def foreground(self):
        return self.fg

    def windows_of(self, processes):
        return [SEEN]

    def activate(self, hwnd):
        self.activated.append(hwnd)
        if self.comes_back is not None:
            self.fg = dict(self.comes_back)
        return True


class FakeInput:
    def __init__(self):
        self.events = []

    def hotkey(self, keys):
        self.events.append(("hotkey", tuple(keys)))

    def write(self, text):
        self.events.append(("write", len(text)))

    def release_all(self):
        self.events.append(("release_all",))

    def release_modifiers(self):
        self.events.append(("release_modifiers",))


def press_ctrl_s(windows, inputs):
    ex = D.DesktopExecutor(windows=windows, inputs=inputs, sleep=lambda s: None, focus_settle_s=0,
                           fake_backends_live=True)
    obs = {"screenshot_id": "s1", "window": {"process": "notepad.exe", "hwnd": SEEN}}
    call = ToolCall(call_id="a1", tool="press_keys", args={"keys": ["ctrl", "s"]})
    return ex, ex.execute(call, observation=obs, stop=threading.Event(), app="Notepad")


# 1) the same window is back in front -> the step continues (no focus_changed), input goes to that window
W, I = FakeWindows({"hwnd": SEEN, "process": "notepad.exe", "title": "notes"}), FakeInput()
ex, res = press_ctrl_s(W, I)
assert res.status == "ok", res
assert W.activated == [SEEN], W.activated
assert I.events == [("hotkey", ("ctrl", "s"))], I.events
assert ex._locked == SEEN, ex._locked

# 2) another window of the same app comes to the front -> fresh read needed, nothing is sent
W, I = FakeWindows({"hwnd": 8, "process": "notepad.exe", "title": "other"}), FakeInput()
_, res = press_ctrl_s(W, I)
assert res.status == "blocked" and res.error.startswith("wrong_window: focus_changed:"), res
assert "re-read" in res.error, res
assert I.events == [], I.events

# 3) activate() reports success but the terminal stays in front -> refused, nothing is sent
W, I = FakeWindows(None), FakeInput()
_, res = press_ctrl_s(W, I)
assert res.status == "blocked" and res.error.startswith("wrong_window: focus_guard:"), res
assert "did not stay in front" in res.error, res
assert I.events == [], I.events

# 4) the same window comes back but the observation has no window handle -> refused before any activation
W, I = FakeWindows({"hwnd": SEEN, "process": "notepad.exe", "title": "notes"}), FakeInput()
ex = D.DesktopExecutor(windows=W, inputs=I, sleep=lambda s: None, focus_settle_s=0, fake_backends_live=True)
res = ex.execute(ToolCall(call_id="a1", tool="press_keys", args={"keys": ["ctrl", "s"]}),
                 observation={"screenshot_id": "s1", "window": {"process": "notepad.exe"}},
                 stop=threading.Event(), app="Notepad")
assert res.status == "blocked" and res.error.startswith("wrong_window: focus_changed:"), res
assert W.activated == [] and I.events == [], (W.activated, I.events)

print("test_focus_same_window OK")
