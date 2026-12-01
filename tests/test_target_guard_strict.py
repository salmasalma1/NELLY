"""Target guard hardening (adapted from the vision package): malformed boxes and bounds are refused in live runs, the window's
right/bottom edges are exclusive, process names with a folder are understood, planner aliases map to apps."""
import sys
sys.path.insert(0, ".")
from vision.target_guard import app_processes, check_target, _norm_proc   # noqa: E402

SCREEN = {"w": 1000, "h": 1000, "left": 0, "top": 0}
WIN = {"process": "notepad.exe", "bounds": [100, 100, 500, 400]}
OBS = {"window": WIN, "screen": SCREEN}
EL = lambda box: {"id": "e1", "bbox_norm": box}                          # noqa: E731

assert _norm_proc(r"C:\Windows\System32\NOTEPAD.EXE") == "notepad"
assert app_processes("notepad.exe") == {"notepad"} and app_processes("calc") == app_processes("calculator")
assert app_processes("Windows Explorer") == app_processes("file explorer") and app_processes("unknown app") == set()
assert check_target(EL([0.2, 0.2, 0.3, 0.3]), {**OBS, "window": {**WIN, "process": r"C:\Windows\notepad.exe"}},
                    "Notepad", live=True) == (True, None)

# right/bottom edges are exclusive: centre exactly on x=500 is outside
assert not check_target(EL([0.49, 0.2, 0.51, 0.3]), OBS, "Notepad", live=True)[0]
assert check_target(EL([0.48, 0.2, 0.50, 0.3]), OBS, "Notepad", live=True)[0]          # centre 490: inside

# malformed input never crashes; live refuses, dry run (fake screen) allows
for bad_el in (EL([0.3, 0.3, 0.2, 0.2]), EL([0.1, 0.1, 1.5, 0.2]), EL(["a", 0, 1, 1]), EL([0.1, 0.1, 0.2]),
               EL([float("nan"), 0.1, 0.2, 0.2])):
    ok, why = check_target(bad_el, OBS, "Notepad", live=True)
    assert not ok and why.startswith("target_outside_window"), (bad_el, why)
    assert check_target(bad_el, OBS, "Notepad", live=False)[0], bad_el
for bad_bounds in ([500, 100, 100, 400], ["x", 1, 2, 3], [0, 0, float("inf"), 10]):
    ok, why = check_target(EL([0.2, 0.2, 0.3, 0.3]), {**OBS, "window": {**WIN, "bounds": bad_bounds}}, "Notepad",
                           live=True)
    assert not ok, bad_bounds
assert not check_target("e1", OBS, "Notepad", live=True)[0]                              # not an element dict
assert check_target(EL([0.2, 0.2, 0.3, 0.3]), {"screen": {"w": 0, "h": 0}}, "Notepad", live=False)[0]

# keyboard actions and open_app have no pointer target: unchanged, always allowed here
assert check_target(None, OBS, "Notepad", live=True) == (True, None)
assert check_target({}, {"window": {"process": "explorer.exe"}}, "Notepad", live=True) == (True, None)

# another process in front is refused (off Windows the owned-dialog proof is unavailable -> refused)
ok, why = check_target(EL([0.2, 0.2, 0.3, 0.3]), {**OBS, "window": {**WIN, "process": "claude.exe", "hwnd": 5}},
                       "Notepad", live=True)
assert not ok and "claude.exe" in why, why
print("test_target_guard_strict OK")
