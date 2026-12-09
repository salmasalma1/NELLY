"""Typing works in any keyboard layout (execution/win_input.py, used by the interim executor).

With an Arabic layout pyautogui typed only the spaces of an English message and never sent Ctrl+V (so Arabic text,
pasted, never arrived) or Ctrl+K. win_input sends text as Unicode characters and shortcuts as fixed key codes.
SendInput is replaced by a recorder: nothing is typed on this machine.
"""
import os
import sys
import types

sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
os.environ.pop("NELLY_LAYOUT_FREE_KEYS", None)
os.environ["NELLY_TEST_CAPTURE_DIR"] = ""        # empty, not unset: llm.py loads .env, which never overrides a set value

from execution import win_input as K                                  # noqa: E402

UNI, UP, EXT = K.KEYEVENTF_UNICODE, K.KEYEVENTF_KEYUP, K.KEYEVENTF_EXTENDEDKEY
sent = []                                                             # (vk, scan, flags) per event


def recorder(n, arr, size):
    assert size == K.ctypes.sizeof(K._INPUT) and size in (28, 40)     # 32-bit / 64-bit INPUT layout
    for i in range(n):
        ki = arr[i].u.ki
        assert arr[i].type == K.INPUT_KEYBOARD
        sent.append((ki.wVk, ki.wScan, ki.dwFlags))
    return n


K._sender = lambda: recorder
K.CHUNK_PAUSE_S = 0


def typed(events):
    """The characters a Unicode-aware app receives: key-down Unicode events, and Enter / Tab as \\n / \\t."""
    out, units = [], []
    for vk, scan, flags in events:
        if flags & UP:
            continue
        if flags & UNI:
            units.append(scan)
        elif vk in (0x0D, 0x09):
            out.append(b"".join(u.to_bytes(2, "little") for u in units).decode("utf-16-le")); units = []
            out.append("\n" if vk == 0x0D else "\t")
    out.append(b"".join(u.to_bytes(2, "little") for u in units).decode("utf-16-le"))
    return "".join(out)


# 1) English, Arabic and decorated letters arrive exactly; no letter is sent as a layout-dependent key
for text in ("hello world", "مرحبا يا نيلي", "𝙽𝚘𝚘𝚍𝚕𝚎 hi", "a7a ya nelly!", "line one\r\nline two\tend"):
    sent.clear()
    K.type_text(text)
    assert typed(sent) == text.replace("\r\n", "\n"), (text, typed(sent))
    assert all(vk == 0 for vk, _, f in sent if f & UNI), "Unicode events carry no virtual key"
    assert not any(vk and not f & UNI for vk, _, f in sent if vk not in (0x0D, 0x09)), "only Enter/Tab as keys"

sent.clear()
K.type_text("𝙽")                                                      # one letter outside the BMP = two UTF-16 units
assert [s for _, s, f in sent if not f & UP] == [0xD835, 0xDE7D], sent

# 2) long text goes in small chunks; the stop switch is checked between chunks
calls = []
K._sender = lambda: (lambda n, a, s: calls.append(n) or n)
K.type_text("x" * (K.CHUNK * 3 + 1))
assert len(calls) == 4 and calls[0] == K.CHUNK * 2, calls             # down + up per character
K._sender = lambda: recorder
sent.clear()
try:
    K.type_text("hello", should_stop=lambda: True)
    raise AssertionError("should have stopped")
except InterruptedError:
    pass
assert sent == [], "stopped before anything was typed"

# 3) shortcuts use fixed key codes: Ctrl+V is 0x11 + 0x56 whatever the layout prints on the keys
sent.clear(); K.press_keys(["ctrl", "v"])
assert sent == [(0x11, 0, 0), (0x56, 0, 0), (0x56, 0, UP), (0x11, 0, UP)], sent
sent.clear(); K.press_keys(["ctrl", "k"])
assert [v for v, _, _ in sent] == [0x11, 0x4B, 0x4B, 0x11]
sent.clear(); K.press_keys(["ctrl", "shift", "esc"])
assert [v for v, _, f in sent] == [0x11, 0x10, 0x1B, 0x1B, 0x10, 0x11]
sent.clear(); K.press_keys(["enter"])
assert sent == [(0x0D, 0, 0), (0x0D, 0, UP)]
sent.clear(); K.press_keys(["alt", "left"])                          # navigation keys are flagged "extended"
assert (0x25, 0, EXT) in sent and (0x25, 0, EXT | UP) in sent
assert K.vk_for("F5") == 0x74 and K.vk_for("/") == 0xBF and K.vk_for("1") == 0x31
sent.clear()
for bad in (["ctrl", "ب"], ["hyperspace"], []):
    try:
        K.press_keys(bad)
        raise AssertionError(f"{bad} should be refused")
    except K.InputError:
        pass
assert sent == [], "a refused shortcut presses nothing, not even the modifiers"

# 4) the interim executor uses it with the real pyautogui; a fake pyautogui (other tests) keeps its own calls
from graph import control                                             # noqa: E402
from execution import desktop_adapter as X                            # noqa: E402
from vision import vision_adapter as V                                # noqa: E402

pg_calls = []


class FailSafe(Exception):
    pass


pg = types.SimpleNamespace(__name__="pyautogui", FailSafeException=FailSafe, FAILSAFE=True, PAUSE=0,
                           click=lambda x, y: pg_calls.append(("click", x, y)),
                           write=lambda *a, **k: pg_calls.append(("write",)),
                           hotkey=lambda *a: pg_calls.append(("hotkey", a)),
                           press=lambda k: pg_calls.append(("press", k)),
                           failSafeCheck=lambda: None, screenshot=lambda p: None)
X._load_pyautogui = lambda: pg
X.SETTLE_S = 0
X.PAUSE_S = 0
V.resolve_point = lambda *a: (640, 360)
os.environ["NELLY_LIVE_INPUT"] = "1"
os.environ.pop("NELLY_DRY_RUN", None)


def req(a, **p):
    return {"action_id": "a1", "task_id": "t1", "action_type": a, "target_element_id": "e1", "application": "Discord",
            "parameters": {"bbox_norm": [.1, .1, .2, .2], **p}, "observation_id": "s1"}


if K.available():
    sent.clear(); pg_calls.clear()
    r = X.execute(req("type", text="hello مرحبا"))
    assert r["status"] == "success" and ("click", 640, 360) in pg_calls, r
    assert typed(sent) == "hello مرحبا" and ("write",) not in pg_calls and not any(c[0] == "hotkey" for c in pg_calls)
    assert "hello" not in str(r) and "مرحبا" not in str(r), "typed text is never written to the result"

    sent.clear(); pg_calls.clear()
    r = X.execute(req("press", keys=["ctrl", "k"]))
    assert r["status"] == "success" and [v for v, _, _ in sent] == [0x11, 0x4B, 0x4B, 0x11] and not pg_calls, r

    r = X.execute(req("press", keys=["ctrl", "hyperspace"]))
    assert r["status"] == "failed" and "no fixed key" in r["error"], r

    control.cancel()                                                  # stop switch while typing -> cancelled
    try:
        orig = X.control.cancelled
        X.control.cancelled = lambda: False                           # let execute() start the action...
        K_stop = K.type_text
        K.type_text = lambda text, should_stop, failsafe: K_stop(text, should_stop=lambda: True, failsafe=failsafe)
        r = X.execute(req("type", text="hello"))
        assert r["status"] == "cancelled" and "typing" in r["error"], r
    finally:
        K.type_text = K_stop
        X.control.cancelled = orig
        control.reset()

    os.environ["NELLY_LAYOUT_FREE_KEYS"] = "0"                        # switched off: pyautogui as before
    sent.clear(); pg_calls.clear()
    X.execute(req("press", keys=["ctrl", "s"]))
    assert ("hotkey", ("ctrl", "s")) in pg_calls and sent == []
    os.environ.pop("NELLY_LAYOUT_FREE_KEYS")

assert not X._layout_free(types.SimpleNamespace(__name__="FakePG"))   # other tests' fake pyautogui: old calls
os.environ.pop("NELLY_LIVE_INPUT")
print("ok")
