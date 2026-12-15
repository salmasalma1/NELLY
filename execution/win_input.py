"""Keyboard input that does not depend on the keyboard layout (Windows).

Why: pyautogui maps every printable character to a key with VkKeyScan ONCE, at import, in the keyboard layout that
is active then. With an Arabic layout (ar-EG) the Latin letters have no key (-1); pyautogui does not check for that
and sends Ctrl+Alt+Shift + VK 255 instead of each letter. Result, measured on 5 Dec 2026:
    write("hello world")  -> only the space arrives        ("it types spaces")
    hotkey("ctrl", "v")   -> no V, so nothing is pasted     ("it types nothing": Arabic text goes through paste)
    hotkey("ctrl", "k")   -> Discord's quick switcher never opens

Here instead:
    type_text(text)   every character is sent as a Unicode character (SendInput + KEYEVENTF_UNICODE), so English,
                      Arabic and decorated letters (𝙽𝚘𝚘𝚍𝚕𝚎) arrive as written in any layout; Enter / Tab are real keys
    press_keys(keys)  shortcuts use FIXED virtual-key codes (V is 0x56 on every layout), so Ctrl+V is Ctrl+V

Both check the stop switch between small chunks, and the pyautogui corner failsafe when a check is given.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

CHUNK = 16              # characters per SendInput call: apps that are busy garble a long queued burst
CHUNK_PAUSE_S = 0.01

# Named keys -> fixed virtual-key codes (the same on every layout)
NAMED_VK = {
    "ctrl": 0x11, "control": 0x11, "ctrlleft": 0xA2, "ctrlright": 0xA3,
    "shift": 0x10, "shiftleft": 0xA0, "shiftright": 0xA1,
    "alt": 0x12, "altleft": 0xA4, "altright": 0xA5, "option": 0x12,
    "win": 0x5B, "winleft": 0x5B, "winright": 0x5C, "command": 0x5B, "super": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "capslock": 0x14, "printscreen": 0x2C, "prtsc": 0x2C, "apps": 0x5D, "menu": 0x5D,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1, "stop": 0xB2,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}
# Keys Windows wants flagged as "extended" (the navigation block, right-hand modifiers, Win, Apps)
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5}
# Punctuation on the US key positions (OEM keys keep their virtual-key code whatever the layout prints on them)
OEM_VK = {";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
          "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}
MODIFIERS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class InputError(RuntimeError):
    """A key or character could not be sent (no key for that name, or Windows refused the input)."""


def available() -> bool:
    return sys.platform == "win32"


def _send(events: list[tuple[int, int, int]]) -> None:
    """events: (vk, scan, flags). One SendInput call; raises InputError when Windows takes fewer than given."""
    if not events:
        return
    arr = (_INPUT * len(events))()
    for i, (vk, scan, flags) in enumerate(events):
        arr[i].type = INPUT_KEYBOARD
        arr[i].u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    sent = _sender()(len(events), arr, ctypes.sizeof(_INPUT))
    if sent != len(events):
        raise InputError(f"Windows accepted {sent} of {len(events)} key events (input blocked by another program?)")


def _sender():
    """SendInput (kept apart so tests can record the events instead of typing)."""
    fn = ctypes.windll.user32.SendInput
    fn.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    fn.restype = wintypes.UINT
    return fn


def _tap(vk: int) -> list[tuple[int, int, int]]:
    ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0
    return [(vk, 0, ext), (vk, 0, ext | KEYEVENTF_KEYUP)]


def _char_events(ch: str) -> list[tuple[int, int, int]]:
    if ch == "\n":
        return _tap(0x0D)                                   # a real Enter (a Unicode LF is ignored by many apps)
    if ch == "\t":
        return _tap(0x09)
    events = []
    data = ch.encode("utf-16-le")                           # 𝙽 and other non-BMP letters are two UTF-16 units
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        events += [(0, unit, KEYEVENTF_UNICODE), (0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return events


def type_text(text: str, should_stop=lambda: False, failsafe=lambda: None) -> None:
    """Type `text` exactly, in any keyboard layout. Stops (InterruptedError) when should_stop() turns True between
    chunks; failsafe() may raise (the pyautogui corner check). Line endings: CRLF / CR become one Enter."""
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    for start in range(0, len(text), CHUNK):
        if should_stop():
            raise InterruptedError("stopped while typing")
        failsafe()
        events = []
        for ch in text[start:start + CHUNK]:
            events += _char_events(ch)
        _send(events)
        time.sleep(CHUNK_PAUSE_S)


def vk_for(key: str) -> int:
    """Fixed virtual-key code for a key name ("ctrl", "enter", "f5") or one character ("v", "1", "/")."""
    k = str(key).strip().lower()
    if k in NAMED_VK:
        return NAMED_VK[k]
    if len(k) == 1:
        if "a" <= k <= "z" or "0" <= k <= "9":
            return ord(k.upper())
        if k in OEM_VK:
            return OEM_VK[k]
        if k == " ":
            return 0x20
    raise InputError(f"no fixed key for {key!r}")


def press_keys(keys: list[str]) -> None:
    """One key, or a shortcut: modifiers down in order, the last key tapped, modifiers up in reverse order."""
    vks = [vk_for(k) for k in keys]                         # every name checked before anything is pressed
    if not vks:
        raise InputError("no keys")
    *held, last = vks
    if len(vks) > 1 and last in MODIFIERS and all(v in MODIFIERS for v in held):
        held, last = vks, None                              # e.g. ["ctrl", "shift"]: press and release them all
    down = [(v, 0, KEYEVENTF_EXTENDEDKEY if v in EXTENDED else 0) for v in held]
    up = [(v, 0, f | KEYEVENTF_KEYUP) for v, _, f in reversed(down)]
    _send(down + (_tap(last) if last is not None else []) + up)
