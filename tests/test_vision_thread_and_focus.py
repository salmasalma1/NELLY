"""Every look runs on ONE long-lived vision thread (the vision package's UI Automation uses per-thread COM: a new thread per
look crashed the process), timeouts still work, and the interim executor implements focus_window. Fakes only."""
import os
import sys
import threading
import time
sys.path.insert(0, ".")
os.environ.pop("NELLY_LIVE_INPUT", None)
os.environ["NELLY_DRY_RUN"] = "1"
from vision import vision_adapter as VA                                  # noqa: E402
from execution import desktop_adapter as DA                              # noqa: E402

seen = []
def fake_once(screenshot=None, target=None, allow_vlm=False, gen=None):
    seen.append(threading.current_thread())
    if target == "slow":
        time.sleep(0.6)
    if target == "boom":
        raise RuntimeError("vision failed")
    return {"schema_version": "0.4", "target": target}
VA._observe_once = fake_once

os.environ["NELLY_VISION_TIMEOUT"] = "5"
for t in ("a", "b", "c"):
    assert VA.observe(target=t)["target"] == t
assert len({id(th) for th in seen}) == 1 and seen[0] is not threading.main_thread()
assert seen[0].name == "nelly-vision" and seen[0].daemon

# the warm-up path uses the same thread
box, done = VA._submit(lambda: threading.current_thread())
assert done.wait(5) and box["data"] is seen[0]

# errors reach the caller; the thread survives
try:
    VA.observe(target="boom")
    raise AssertionError("error swallowed")
except RuntimeError as e:
    assert "vision failed" in str(e)

# a slow look times out, its late result is dropped, the same thread serves the next look
os.environ["NELLY_VISION_TIMEOUT"] = "0.2"
try:
    VA.observe(target="slow")
    raise AssertionError("no timeout")
except TimeoutError:
    pass
os.environ["NELLY_VISION_TIMEOUT"] = "5"
assert VA.observe(target="after")["target"] == "after"
assert all(th is seen[0] for th in seen)
os.environ.pop("NELLY_VISION_TIMEOUT")

# focus_window: supported, dry run says what it would do, never starts a program
assert "focus_window" in DA.supported_actions()
r = DA.execute({"action_id": "a1", "task_id": "t", "action_type": "focus_window", "application": "Notepad"})
assert r["status"] == "success" and r["output"]["dry_run"] and r["output"]["would_focus"] == "Notepad", r
r = DA.execute({"action_id": "a2", "task_id": "t", "action_type": "focus_window", "application": ""})
assert r["status"] == "failed" and r["output"]["reject_code"] == "bad_request", r

# live, no window of the app open: failed window_not_found (nothing launched, nothing pressed)
pressed = []
class FakePG:
    def press(self, k): pressed.append(k)
os.environ.pop("NELLY_DRY_RUN"); os.environ["NELLY_LIVE_INPUT"] = "1"
DA._load_pyautogui = lambda: FakePG()
DA._app_windows = lambda app: []
r = DA.execute({"action_id": "a3", "task_id": "t", "action_type": "focus_window", "application": "Notepad"})
assert r["status"] == "failed" and r["output"]["reject_code"] == "window_not_found" and pressed == [], r
os.environ.pop("NELLY_LIVE_INPUT"); os.environ["NELLY_DRY_RUN"] = "1"
print("test_vision_thread_and_focus OK")
