"""The planner and worker prompts cover complex and varied requests (any language, conditions, references,
repetition, pop-ups), and the worker never offers actions no executor implements. Fake model only."""
import sys
sys.path.insert(0, ".")
import llm                                                       # noqa: E402
import reasoning                                                 # noqa: E402
from graph import action_decider as D                            # noqa: E402

P = reasoning.SYSTEM
for must in ("any language", "Egyptian", "conditions", "references", "repetition", "implicit steps",
             "Any Windows application", "never translate it", "in English", "sensible default",
             "cannot be undone", "user's language", "change the approach", "Never send the same failing plan",
             "NOTHING more", "Run dialog", "Prefer the keyboard"):
    assert must in P, must
assert "D:\\nelly\\notes.txt" in P                               # single backslashes in the prompt

W = D.SYSTEM_LOOP
for must in ("whatever words or language", "Arabic", "changed nothing", "do NOT repeat", "pop-up",
             "safe direction", "ctrl+a", "truly indistinguishable", "Do only this sub-goal", "prefer a shortcut",
             "احذف", "Recycle Bin", "shift+delete"):
    assert must in W, must
allowed_line = W.split("Allowed actions:")[1].split("\n")[0]
assert "save_file" not in allowed_line and "create_folder" not in allowed_line and "focus_window" in allowed_line

# the loop refuses save_file / create_folder (no executor implements them) instead of failing later
ctx = {"app": "Notepad", "window_title": "x", "elements": [], "total_elements": 0, "quality": {"score": 0.9},
       "needs_review": False}
llm.chat_json = lambda s, u, **k: {"action": "save_file", "path": "C:\\a.txt", "why": "save"}
out = D.decide_next("Notepad", "Notepad: save as a.txt", "title shows a.txt", [], [], ctx)
assert out["status"] == "unresolved" and "ctrl+s" in out["why"], out

# a planner answer with a condition and Arabic literal text passes validation unchanged
plan = [{"node": "File Explorer: open Documents\\Reports", "app": "File Explorer", "worker": "native",
         "flag": "the address bar shows Documents > Reports",
         "steps": ["open Documents", "if a folder named Reports is not there, create it", "open Reports"]},
        {"node": "Notepad: write the note and save it", "app": "Notepad", "worker": "native",
         "flag": "the title bar shows ملاحظة.txt",
         "steps": ["open Notepad", "type exactly: اجتماع الساعة ٣", "save it in Documents\\Reports as ملاحظة.txt"]}]
nodes, problems = reasoning.validate_plan(plan)
assert not problems and nodes[1]["steps"][1] == "type exactly: اجتماع الساعة ٣", problems
print("test_broad_prompts OK")
