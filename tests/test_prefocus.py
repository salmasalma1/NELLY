import os as _o0; _o0.environ.setdefault("NELLY_DRY_RUN", "1")  # tests never move the real mouse
"""In a live run the worker focuses the app BEFORE the first look when another program is in front, so no look is
spent on the wrong window; never in a dry run, never for an app that is not running, never with the bridge executor.
Fakes only: no model, no screen, no click.
"""
import os
import sys
import types

sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
os.environ.pop("NELLY_LIVE_INPUT", None)
os.environ["NELLY_TEST_CAPTURE_DIR"] = ""        # empty, not unset: llm.py loads .env, which never overrides a set value

# ---- focus the app before the first look ---------------------------------------------------------------------
import llm                                                            # noqa: E402
import graph.subgraphs.app_subgraph as A                             # noqa: E402

BTN = {"id": "e1", "type": "button", "text": "Send", "bbox_norm": [.1, .1, .2, .2], "confidence": .9,
       "clickable": True, "source": "fast"}


def ctx(proc):
    return {"app": "Discord", "elements": [BTN], "all_elements": [BTN], "needs_review": False,
            "vision_source": "t", "warnings": [], "quality": {"score": .9, "reasons": []}, "status": "ok",
            "window_title": "w", "window": {"process": proc, "bounds": [0, 0, 1000, 1000]},
            "screen": {"w": 1000, "h": 1000, "left": 0, "top": 0}}


def run(foreground, live=True, running=True, module="execution.desktop_adapter"):
    calls, looks = [], []

    def perceive(app, target, screenshot=None, scenario=None):
        looks.append(calls[:])                                        # what had been done before this look
        return ctx("discord.exe")

    def execute(req):
        calls.append(req["action_type"])
        return {"action_id": req["action_id"], "task_id": req["task_id"], "status": "success",
                "verification_status": "not_verified", "strategy_used": "fake", "duration_ms": 0,
                "output": {"dry_run": False}, "error": None, "screenshot_after_ref": None}
    A.perceive_screen = perceive
    A.desktop_adapter = types.SimpleNamespace(execute=execute, live_requested=lambda: live, __name__=module)
    A.HAS_ADAPTER = True
    A.foreground_process = lambda: foreground
    A.app_running = lambda app: running
    A.check_target = lambda element, c, app, live=False: (True, None)
    llm.available = lambda: True
    llm.chat_json = lambda s, u, **k: {"action": "finish", "why": "done"}
    r = A.run_app_subgraph("Discord", "open the chat", ["open"], "t", flag="x", max_actions=1)
    return r, calls, looks


# VS Code in front, Discord running, live: focus first, and the first look already comes after it
r, calls, looks = run("Code.exe")
assert calls == ["focus_window"] and looks[0] == ["focus_window"], (calls, looks)
assert r.get("prefocus") == ["Code.exe"] and r["status"] == "completed", r

# Discord already in front: nothing extra
r, calls, _ = run("Discord.exe")
assert calls == [] and not r.get("prefocus"), calls

# dry run, app not running, unknown foreground, the strict bridge executor: no early focus
for kw in ({"live": False}, {"running": False}, {"running": None}, {"module": "execution.executor_bridge"}):
    r, calls, _ = run("Code.exe", **kw)
    assert calls == [] and not r.get("prefocus"), (kw, calls)
r, calls, _ = run(None)
assert calls == [], calls
print("ok")
