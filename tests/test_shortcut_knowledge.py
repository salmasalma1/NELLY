"""Keyboard-shortcut knowledge: the worker sees the shortcuts of ITS app only, dangerous combinations are refused in
code, and the planner prompt prefers typing a known path. Fake model only."""
import sys
sys.path.insert(0, ".")
import llm                                                                  # noqa: E402
import reasoning                                                            # noqa: E402
from graph import action_decider as D                                       # noqa: E402
from knowledge.shortcuts import shortcuts_for, is_banned, known_apps, app_key  # noqa: E402

# 1) per-app blocks; aliases; Windows and file dialogs always included
n, e = shortcuts_for("Notepad"), shortcuts_for("explorer")
assert "ctrl+shift+s" in n and "ctrl+shift+n" not in n                      # Explorer's new-folder not in Notepad
assert "ctrl+shift+n" in e and "ctrl+l" in e and "File name" in e
assert "win+e" in shortcuts_for("Some Unknown App") and "Never press" in shortcuts_for(None)
assert app_key("Google Chrome") == "browser" and "file explorer" in known_apps()
assert len(n) < 1500                                                        # stays small in the prompt

# 2) banned combinations, with key aliases; ordinary shortcuts pass
for keys in (["win", "l"], ["WINLEFT", "r"], ["control", "alt", "delete"], ["alt", "f4"], ["shift", "del"]):
    assert is_banned(keys), keys
for keys in (["ctrl", "s"], ["ctrl", "l"], ["delete"], ["alt", "tab"], ["win", "e"]):
    assert not is_banned(keys), keys                                        # delete still ASKS (safety port)

# 3) the decider prompt carries the app's shortcuts, and a banned press is refused before safety
seen = {}
def fake_chat(system, user, **k):
    seen["system"], seen["user"] = system, user
    return {"action": "press", "keys": ["win", "r"], "why": "run box"}
llm.chat_json = fake_chat
ctx = {"app": "Notepad", "window_title": "Untitled - Notepad", "elements": [], "total_elements": 0,
       "quality": {"score": 0.9}, "needs_review": False}
out = D.decide_next("Notepad", "Notepad: save the file", "title shows a.txt", [], [], ctx)
assert "Keyboard shortcuts:" in seen["user"] and "ctrl+shift+s" in seen["user"], seen["user"][:300]
assert "ctrl+shift+n" not in seen["user"]                                   # not another app's shortcuts
assert "prefer a shortcut" in seen["system"] and seen["system"] == D.SYSTEM_LOOP
assert out["status"] == "unresolved" and "never allowed" in out["why"], out

llm.chat_json = lambda s, u, **k: {"action": "press", "keys": ["ctrl", "shift", "s"], "why": "save as"}
out = D.decide_next("Notepad", "Notepad: save the file", "title shows a.txt", [], [], ctx)
assert out["status"] == "ok" and out["params"]["keys"] == ["ctrl", "shift", "s"], out

# 4) the planner prefers typing a known path, and never plans the Run dialog or lock screen unasked
assert "Prefer the keyboard" in reasoning.SYSTEM and "Ctrl+L" in reasoning.SYSTEM
assert "Run dialog" in reasoning.SYSTEM
assert "D:\\nelly\\notes.txt" in reasoning.SYSTEM                          # single backslashes in the prompt
print("test_shortcut_knowledge OK")
