"""
Windows check for the execution router and its locks (Stage 1: desktop executor only). It grows with each stage.

  python tools/windows_backend_check.py                       # nothing is clicked or typed: W0 only, the rest PENDING
  $env:NELLY_LIVE_INPUT = "1"; python tools/windows_backend_check.py                     # real input, asks once first
  $env:NELLY_LIVE_INPUT = "1"; python tools/windows_backend_check.py --executor desktop  # the same, desktop executor

  W0 a browser request is refused and never reaches the desktop executor        (any system)
  W1 the router opens Notepad
  W2 two threads type into Notepad at the same moment: the texts are not mixed, the executor never runs twice at
     once, and Notepad stays in front the whole time
  W3 stop while one thread is typing and another one waits: typing ends early, the waiting one types nothing, and
     no lock is left behind
  W4 after the stop was reset, the router works again

Close every Notepad window first: the check refuses to type when Notepad is already open or shows any text (Windows 11
restores old tabs). Hands off the mouse and keyboard while it runs. Emergency stop: mouse into a screen corner.
No vision model and no API key are used. Exit code: 0 all passed, 1 something failed, 3 live checks still pending.
"""
import argparse
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NELLY_PERSIST", "0")
from execution import router                                             # noqa: E402
from graph import control                                                # noqa: E402

LIVE = ("W1", "W2", "W3", "W4")
results = {}


def verdict(name, ok, detail=""):
    results[name] = "PASS" if ok else "FAIL"
    print(f"  {name} {results[name]}  {detail}")
    return ok


class Desk:
    """The chosen executor behind the router, and the test Notepad."""

    def __init__(self, kind):
        import desktop_executor_check as helpers                         # noqa: PLC0415  (window helpers, same folder)
        self.kind, self.helpers, self.hwnd = kind, helpers, None
        self.active, self.most = 0, 0
        self._count = threading.Lock()
        if kind == "desktop":
            from execution import executor_bridge as X                   # noqa: PLC0415
        else:
            from execution import desktop_adapter as X                   # noqa: PLC0415
            from vision import vision_adapter                            # noqa: PLC0415
            vision_adapter.resolve_point = lambda *a, **k: self.point()  # no vision here: a fixed point in Notepad
        self.adapter = X

    def point(self):
        import win32gui                                                  # noqa: PLC0415
        left, top, right, bottom = win32gui.GetWindowRect(self.helpers._edit_control(self.hwnd))
        return (left + right) // 2, (top + bottom) // 2

    def windows(self):
        return self.helpers._windows(process="notepad.exe")

    def text(self):
        return self.helpers.read_text(self.hwnd)

    def foreground(self):
        import win32gui                                                  # noqa: PLC0415
        return win32gui.GetForegroundWindow()

    def _execute(self, req):
        with self._count:
            self.active += 1
            self.most = max(self.most, self.active)
        try:
            return self.adapter.execute(req)
        finally:
            with self._count:
                self.active -= 1

    def send(self, action, params, target=None):
        obs = self.helpers.build_observation(self.hwnd) if self.kind == "desktop" and target else None
        req = self.helpers.request(action, "Notepad", params, target=target, obs=obs)
        req["strategy"] = "desktop_adapter"
        return router.execute(req, {"desktop": self._execute})

    def type(self, text):
        return self.send("type", {"text": text}, target="e1")


def together(*calls):
    """Run the calls at the same moment in their own threads -> their results (an exception becomes a result)."""
    gate, out = threading.Barrier(len(calls)), [None] * len(calls)

    def go(i, fn):
        gate.wait()
        try:
            out[i] = fn()
        except Exception as e:                                           # noqa: BLE001
            out[i] = {"status": "exception", "error": f"{type(e).__name__}: {e}"}
    ts = [threading.Thread(target=go, args=(i, fn), daemon=True) for i, fn in enumerate(calls)]
    [t.start() for t in ts]
    return ts, out


def short(r):
    return f"{(r or {}).get('status')}{': ' + str(r['error'])[:120] if r and r.get('error') else ''}"


def w0():
    calls = []
    r = router.execute({"action_id": "w0", "task_id": "check", "action_type": "click", "application": "Chrome",
                        "strategy": "browser_adapter", "parameters": {}}, {"desktop": calls.append})
    return verdict("W0", r["status"] == "blocked" and not calls, short(r))


def w1(d):
    if d.windows():
        return verdict("W1", False, "Notepad is already open: close every Notepad window and run this again")
    r = d.send("open_app", {"app": "Notepad"})
    end = time.time() + 10
    while not d.windows() and time.time() < end:
        time.sleep(0.2)
    found = d.windows()
    d.hwnd = found[0] if found else None
    time.sleep(1.0)
    if not d.hwnd:
        return verdict("W1", False, f"no Notepad window appeared ({short(r)})")
    text = d.text()
    if text is None:
        return verdict("W1", False, "Notepad's text area was not found, so nothing can be checked")
    if text.strip():
        return verdict("W1", False, "Notepad restored an old text: nothing was typed. Open an empty tab, close "
                                    "Notepad and run this again")
    return verdict("W1", r["status"] == "success", short(r))


def w2(d):
    a, b = "1" * 120, "2" * 120
    d.most, elsewhere = 0, 0
    ts, out = together(lambda: d.type(a + "\n"), lambda: d.type(b + "\n"))
    while any(t.is_alive() for t in ts):
        elsewhere += d.foreground() != d.hwnd
        time.sleep(0.02)
    time.sleep(0.5)
    lines = sorted(x for x in (d.text() or "").splitlines() if x.strip())
    ok = [r["status"] for r in out] == ["success", "success"] and lines == [a, b] and d.most == 1 and not elsewhere
    return verdict("W2", ok, f"{[short(r) for r in out]}; texts intact: {lines == [a, b]}; at once: {d.most}; "
                             f"times another window was in front: {elsewhere}")


def w3(d):
    before = len(d.text() or "")
    long = "3" * (40000 if d.kind == "desktop" else 4000)                # the desktop executor pastes 200 at a time
    ts, out = together(lambda: d.type(long))
    end = time.time() + 5
    while not router.LOCKS.held() and time.time() < end:
        time.sleep(0.005)
    ts2, out2 = together(lambda: d.type("4" * 50))                       # this one has to wait for the first
    end = time.time() + 10                                               # stop only once typing is really under way
    while not ("3" in (d.text() or "") and router.LOCKS._queue) and time.time() < end and ts[0].is_alive():
        time.sleep(0.01)
    control.cancel()
    [t.join(30) for t in ts + ts2]
    time.sleep(0.5)
    text = d.text() or ""
    typed = text.count("3")
    ok = (out[0] or {}).get("status") == (out2[0] or {}).get("status") == "cancelled" and typed < len(long) \
        and "4" not in text and not router.LOCKS.held() and len(text) >= before
    return verdict("W3", ok, f"typing: {short(out[0])}, {typed} of {len(long)} characters; waiting: {short(out2[0])}; "
                             f"locks left: {router.LOCKS.held()}")


def w4(d):
    control.reset()
    r = d.type("\n5555")
    time.sleep(0.5)
    return verdict("W4", r["status"] == "success" and "5555" in (d.text() or ""), short(r))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--executor", choices=("interim", "desktop"), default="interim")
    a = ap.parse_args()
    from execution.desktop_adapter import _load_pyautogui, live_requested   # noqa: PLC0415
    live = live_requested() and sys.platform == "win32"
    print(f"executor: {a.executor}   mode: {'LIVE' if live else 'nothing is clicked or typed'}")
    w0()
    if not live:
        results.update({n: "PENDING" for n in LIVE})
        print(f"  {', '.join(LIVE)} PENDING  (need Windows and NELLY_LIVE_INPUT=1)")
        return finish()
    if a.executor == "desktop":
        from nelly_vision.capture import set_dpi_awareness               # noqa: PLC0415
        set_dpi_awareness()                                              # before any window call (vision package rule)
    if _load_pyautogui() is None:                                        # also makes this process DPI aware
        print("pyautogui is not installed: run pip install -r requirements.txt")
        return 1
    if input("This opens Notepad and types into it for about 20 seconds. Start? [y/N] ").strip().lower() != "y":
        results.update({n: "PENDING" for n in LIVE})
        return finish()
    desk = Desk(a.executor)
    control.reset()
    for check, name in ((w1, "W1"), (w2, "W2"), (w3, "W3"), (w4, "W4")):
        try:
            passed = check(desk)
        except Exception as e:                                           # noqa: BLE001
            passed = verdict(name, False, f"{type(e).__name__}: {e}")
        if not passed:
            break                                                        # never type on after something went wrong
    results.update({n: "NOT RUN" for n in LIVE if n not in results})
    print("You can close the test Notepad now (choose Don't save).")
    return finish()


def finish():
    print("SUMMARY: " + "  ".join(f"{n} {r}" for n, r in results.items()))
    values = set(results.values())
    return 1 if "FAIL" in values else 3 if values - {"PASS"} else 0


if __name__ == "__main__":
    sys.exit(main())
