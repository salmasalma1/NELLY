"""
Keyboard shortcuts NELLY may use, per application.

Why: one look at the screen costs seconds (OCR), so a reliable shortcut that replaces two or three clicks makes a
task much faster and less fragile. The worker sees ONLY the shortcuts of the app it is working in (plus Windows
and file dialogs), so the prompt stays small.

Safety is not decided here. Every key press still goes through the safety port: Delete asks the user, and the
always-ask list applies as usual. `risk` is only a note for the model. A few combinations are never allowed at
all (BANNED): they lock the PC, open a command runner or the system menu, and the worker refuses them in code.

Edit the tables below to add apps or shortcuts. Keys use the executor's names: ctrl, alt, shift, win, enter, esc,
tab, delete, backspace, up, down, left, right, home, end, f1..f12, letters and digits.
"""
from typing import Dict, List, Optional, Tuple

# (keys, what it does, risk note or "")
Shortcut = Tuple[Tuple[str, ...], str, str]

WINDOWS: List[Shortcut] = [
    (("win", "e"), "open a new File Explorer window", ""),
    (("win", "d"), "show the desktop (press again to come back)", ""),
    (("alt", "tab"), "switch to the previous window", ""),
    (("win", "up"), "maximize the window in front", ""),
    (("esc",), "close an open menu or cancel a dialog without doing anything", ""),
]

# Save As / Open dialogs of any program
FILE_DIALOG: List[Shortcut] = [
    (("alt", "n"), "jump to the File name box", ""),
    (("alt", "d"), "jump to the dialog's address bar (type a folder path, then Enter)", ""),
    (("enter",), "Save / Open with what is in File name. A full path such as D:\\nelly\\notes.txt saves there "
                 "directly, without browsing", "writes a file when saving"),
    (("esc",), "cancel the dialog", ""),
]

APPS: Dict[str, List[Shortcut]] = {
    "notepad": [
        (("ctrl", "n"), "new tab (an empty document)", ""),
        (("ctrl", "s"), "save (opens Save As the first time)", "writes a file"),
        (("ctrl", "shift", "s"), "Save As dialog", ""),
        (("ctrl", "o"), "Open dialog", ""),
        (("ctrl", "a"), "select all text", ""),
        (("ctrl", "f"), "find", ""),
        (("ctrl", "h"), "find and replace", ""),
        (("ctrl", "z"), "undo", ""),
        (("ctrl", "end"), "move the cursor to the end of the text", ""),
        (("ctrl", "w"), "close this tab (asks to save if there are changes)", "closes"),
    ],
    "file explorer": [
        (("ctrl", "l"), "focus the address bar: type a full path (C:\\Users\\...\\Documents) and press Enter "
                        "to go straight there", ""),
        (("ctrl", "f"), "focus the search box", ""),
        (("ctrl", "shift", "n"), "new folder (then type its name and press Enter)", "creates a folder"),
        (("f2",), "rename the selected item (type the new name, Enter)", "renames"),
        (("enter",), "open the selected item", ""),
        (("alt", "up"), "go to the parent folder", ""),
        (("alt", "left"), "go back", ""),
        (("ctrl", "a"), "select all items", ""),
        (("ctrl", "c"), "copy the selected items", ""),
        (("ctrl", "v"), "paste here", "creates files"),
        (("delete",), "move the selected items to the Recycle Bin", "destructive: always asks the user"),
    ],
    "calculator": [
        (("esc",), "clear", ""),
        (("enter",), "show the result (=)", ""),
        (("backspace",), "delete the last digit", ""),
        (("ctrl", "c"), "copy the result", ""),
        (("alt", "1"), "standard mode", ""),
        (("alt", "2"), "scientific mode", ""),
    ],
    "browser": [
        (("ctrl", "l"), "focus the address bar: type a web address and press Enter", ""),
        (("ctrl", "t"), "new tab", ""),
        (("ctrl", "w"), "close this tab", "closes"),
        (("ctrl", "tab"), "next tab", ""),
        (("ctrl", "f"), "find on the page", ""),
        (("f5",), "reload the page", ""),
        (("alt", "left"), "go back", ""),
    ],
    "discord": [
        (("ctrl", "k"), "quick switcher: type a server, channel or person's name and press Enter to jump straight "
                        "there (the fastest way to open a chat)", ""),
        (("alt", "up"), "previous channel in this server", ""),
        (("alt", "down"), "next channel in this server", ""),
        (("ctrl", "alt", "up"), "previous server", ""),
        (("ctrl", "alt", "down"), "next server", ""),
        (("esc",), "close a pop-up or menu", ""),
        (("shift", "enter"), "new line inside the message without sending", ""),
        (("enter",), "send the message in the message box", "sends: always asks the user"),
    ],
    "whatsapp": [
        (("ctrl", "f"), "search chats: type a name, then pick the chat", ""),
        (("ctrl", "n"), "new chat", ""),
        (("esc",), "close the search or a pop-up", ""),
        (("shift", "enter"), "new line inside the message without sending", ""),
        (("enter",), "send the message", "sends: always asks the user"),
    ],
    "telegram": [
        (("esc",), "close a pop-up or leave the search", ""),
        (("shift", "enter"), "new line inside the message without sending", ""),
        (("enter",), "send the message", "sends: always asks the user"),
    ],
    "teams": [
        (("ctrl", "e"), "go to the search box at the top", ""),
        (("ctrl", "n"), "start a new chat", ""),
        (("ctrl", "shift", "m"), "mute or unmute in a call", ""),
        (("ctrl", "shift", "o"), "camera on or off in a call", ""),
        (("shift", "enter"), "new line inside the message without sending", ""),
        (("enter",), "send the message", "sends: always asks the user"),
    ],
    "zoom": [
        (("alt", "a"), "mute or unmute the microphone", ""),
        (("alt", "v"), "start or stop the video", ""),
    ],
    "outlook": [
        (("ctrl", "n"), "new email", ""),
        (("ctrl", "r"), "reply to the selected email", ""),
        (("ctrl", "e"), "search mail", ""),
        (("ctrl", "enter"), "send the email being written", "sends: always asks the user"),
    ],
    "office": [
        (("ctrl", "n"), "new document", ""),
        (("ctrl", "o"), "open a file", ""),
        (("ctrl", "s"), "save (asks for a name the first time)", "writes a file"),
        (("f12",), "Save As dialog", ""),
        (("ctrl", "a"), "select all", ""),
        (("ctrl", "b"), "bold", ""),
        (("ctrl", "i"), "italic", ""),
        (("ctrl", "u"), "underline", ""),
        (("ctrl", "z"), "undo", ""),
        (("ctrl", "y"), "redo", ""),
        (("ctrl", "f"), "find", ""),
        (("ctrl", "h"), "find and replace", ""),
        (("ctrl", "home"), "go to the start (Excel: cell A1)", ""),
    ],
    "excel": [
        (("ctrl", "g"), "Go To: type a cell such as B7 and press Enter", ""),
        (("f2",), "edit the selected cell", ""),
        (("tab",), "move to the cell on the right", ""),
        (("enter",), "confirm the cell and move down", ""),
    ],
    "powerpoint": [
        (("ctrl", "m"), "new slide", ""),
        (("f5",), "start the slide show from the beginning", ""),
        (("esc",), "end the slide show", ""),
    ],
    "paint": [
        (("ctrl", "n"), "new picture", ""),
        (("ctrl", "s"), "save", "writes a file"),
        (("ctrl", "z"), "undo", ""),
    ],
    "spotify": [
        (("space",), "play or pause", ""),
        (("ctrl", "l"), "go to search: type a song or artist and press Enter", ""),
        (("ctrl", "right"), "next track", ""),
        (("ctrl", "left"), "previous track", ""),
        (("ctrl", "up"), "volume up", ""),
        (("ctrl", "down"), "volume down", ""),
    ],
    "vlc": [
        (("space",), "play or pause", ""),
        (("f",), "full screen on or off", ""),
        (("m",), "mute or unmute", ""),
        (("ctrl", "o"), "open a file", ""),
        (("ctrl", "up"), "volume up", ""),
        (("ctrl", "down"), "volume down", ""),
    ],
    "magnifier": [
        (("win", "+"), "zoom in (starts Magnifier if it is off)", ""),
        (("win", "-"), "zoom out", ""),
        (("win", "esc"), "turn Magnifier off", ""),
    ],
    "narrator": [
        (("ctrl", "win", "enter"), "turn Narrator on or off", ""),
    ],
}
# Excel and PowerPoint get the shared Office list too (see shortcuts_for).
# Calculator digits and + - * / are typed as text into the calculator; no shortcut is needed for them.

_ALIASES = {"explorer": "file explorer", "windows explorer": "file explorer", "notepad.exe": "notepad",
            "calc": "calculator", "chrome": "browser", "google chrome": "browser", "edge": "browser",
            "microsoft edge": "browser", "firefox": "browser", "brave": "browser", "word": "office",
            "wordpad": "office"}
# apps that get the shared Office list in addition to their own
_WITH_OFFICE = ("excel", "powerpoint")

# Never pressed by the agent: lock screen, Run dialog (runs commands), system/security screens, power user menu,
# task manager, and closing a window with Alt+F4 (on the desktop it opens the shut-down dialog).
BANNED_SHOWN = [("win", "l"), ("win", "r"), ("win", "x"), ("ctrl", "alt", "delete"), ("ctrl", "shift", "esc"),
                ("alt", "f4"), ("shift", "delete")]
BANNED = [set(c) for c in BANNED_SHOWN] + [{"ctrl", "alt", "del"}, {"shift", "del"}]
_KEY_ALIASES = {"control": "ctrl", "return": "enter", "escape": "esc", "winleft": "win", "winright": "win",
                "windows": "win", "cmd": "win"}


def app_key(app: Optional[str]) -> str:
    """Shortcut-table key for an app name. Names the app catalog knows ("Microsoft Word", "discord.exe") are
    first mapped to the catalog's key, so the planner's spelling does not matter."""
    key = str(app or "").strip().lower()
    if key not in APPS and key not in _ALIASES:
        try:
            from knowledge.apps import app_key as catalog_key          # noqa: PLC0415
            key = catalog_key(key) or key
        except Exception:                                            # noqa: BLE001
            pass
    return _ALIASES.get(key, key)


def _norm_keys(keys) -> set:
    return {_KEY_ALIASES.get(str(k).strip().lower(), str(k).strip().lower()) for k in keys or []}


def is_banned(keys) -> bool:
    """True when the key combination is one the agent must never press (exact set match)."""
    pressed = _norm_keys(keys)
    return any(pressed == combo for combo in BANNED)


def _lines(items: List[Shortcut]) -> List[str]:
    out = []
    for keys, what, risk in items:
        out.append(f"  {'+'.join(keys)}: {what}" + (f" [{risk}]" if risk else ""))
    return out


def shortcuts_for(app: Optional[str]) -> str:
    """The shortcut block for ONE app (plus file dialogs and Windows). Empty string never: Windows is always there."""
    parts = []
    key = app_key(app)
    items = list(APPS.get(key) or [])
    if key in _WITH_OFFICE:
        items += APPS["office"]
    if items:
        parts.append(f"{app}:")
        parts += _lines(items)
    parts.append("Save As / Open dialogs:")
    parts += _lines(FILE_DIALOG)
    parts.append("Windows:")
    parts += _lines(WINDOWS)
    parts.append("Never press: " + ", ".join("+".join(c) for c in BANNED_SHOWN) + ".")
    return "\n".join(parts)


def known_apps() -> List[str]:
    return sorted(APPS)
