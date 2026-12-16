import os as _o0; _o0.environ.setdefault("NELLY_DRY_RUN", "1")
"""Live key presses need the app to have the keyboard focus: the capture can show the app's window while another
window (a terminal) is in front, and the keys would land there. One focus try, else the press is not sent and the
loop looks again. The trace row keeps key names. Fakes only: nothing is pressed."""
import os
import sys
import types
sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
os.environ.pop("NELLY_LIVE_INPUT", None)
import llm                                                          # noqa: E402
import graph.subgraphs.app_subgraph as A                           # noqa: E402

CTX = {"app": "Discord", "elements": [], "all_elements": [], "needs_review": False, "vision_source": "t",
       "warnings": [], "quality": {"score": .9, "reasons": []}, "status": "ok",
       "window": {"process": "Discord.exe", "bounds": [0, 0, 100, 100]}}
A.perceive_screen = lambda app, target, screenshot=None, scenario=None: CTX
calls = []


def execute(req):
    calls.append(req["action_type"])
    return {"action_id": req["action_id"], "task_id": req["task_id"], "status": "success",
            "verification_status": "not_verified", "strategy_used": "fake", "duration_ms": 0,
            "output": {"dry_run": False}, "error": None, "screenshot_after_ref": None}


A.desktop_adapter = types.SimpleNamespace(execute=execute, live_requested=lambda: True)    # a live run
A.HAS_ADAPTER = True
llm.available = lambda: True
A.app_running = lambda app: True      # fixed: the result must not depend on Discord being open on this PC
press = {"action": "press", "keys": ["ctrl", "k"], "why": "quick switcher"}
finish = {"action": "finish", "why": "done"}


def run(fg_seq, answers=None):
    calls.clear()
    fg = list(fg_seq)
    A.foreground_process = lambda: fg.pop(0) if len(fg) > 1 else fg[0]
    seq = list(answers or [press, finish])
    llm.chat_json = lambda s, u, **k: seq.pop(0) if len(seq) > 1 else seq[0]
    return A.run_app_subgraph("Discord", "open the server", ["ctrl+k"], "t", flag="x", max_actions=2)


# Discord already has the focus: the press goes out
r = run(["Discord.exe"])
assert calls == ["press"] and r["status"] == "completed", (calls, r)
assert r["actions"][-1]["keys"] == ["ctrl", "k"], r["actions"][-1]

# a terminal has the focus, focus_window fixes it: focus, then the press
r = run(["WindowsTerminal.exe", "Discord.exe"])
assert calls == ["focus_window", "press"] and r["status"] == "completed", (calls, r)

# the focus never comes back: no press is ever sent
r = run(["devin.exe"], answers=[press])                          # the model keeps asking for the press
assert "press" not in calls and r["status"] == "needs_regrounding" and "keyboard focus is on 'devin.exe'" in r["error"], (calls, r)

# unknown foreground (not Windows): no blocking
r = run([None])
assert calls == ["press"], calls

# the approval prompt (y/n in the terminal) moves the focus AFTER the first look: the check runs after Safety,
# so Discord is focused again before Enter goes out
state = {"fg": "Discord.exe"}


class PromptingSafety:
    def check(self, req):
        if req["action_type"] == "press":
            state["fg"] = "devin.exe"                      # the user typed "y" in the terminal
        return {"decision": "approved", "risk_level": "low", "mock": True}


def execute2(req):
    calls.append(req["action_type"])
    if req["action_type"] == "focus_window":
        state["fg"] = "Discord.exe"
    return {"action_id": req["action_id"], "task_id": req["task_id"], "status": "success",
            "verification_status": "not_verified", "strategy_used": "fake", "duration_ms": 0,
            "output": {"dry_run": False}, "error": None, "screenshot_after_ref": None}


calls.clear()
A.get_safety = lambda: PromptingSafety()
A.desktop_adapter = types.SimpleNamespace(execute=execute2, live_requested=lambda: True)
A.foreground_process = lambda: state["fg"]
seq = [{"action": "press", "keys": ["enter"], "why": "send"}, finish]
llm.chat_json = lambda s, u, **k: seq.pop(0) if len(seq) > 1 else seq[0]
r = A.run_app_subgraph("Discord", "send it", ["enter"], "t", flag="x", max_actions=2)
assert calls == ["focus_window", "press"] and state["fg"] == "Discord.exe", calls
print("ok")
