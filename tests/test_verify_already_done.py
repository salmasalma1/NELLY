"""When the decider finishes with NO action because the goal was already met (the app is already open), the rule
verifier does not fail it as "no_steps_done": it looks at the screen instead, and passes only with evidence.
Fakes only: no model, no screen."""
import sys
sys.path.insert(0, ".")
import llm                                                           # noqa: E402
import verifier as V                                                 # noqa: E402

llm.available = lambda: True
# fake text-only model: says yes only when the screen text it gets shows a Discord window
llm.chat_json = lambda system, user, **k: ({"passed": True, "confidence": 0.8, "reason": "Discord window",
                                            "evidence": "window title Discord"}
                                           if "Discord" in user.split("Done when")[-1].split("Screen")[-1]
                                           else {"passed": False, "confidence": 0.8, "reason": "not shown",
                                                 "evidence": "another window"})
node = {"node": "Discord: open the application", "flag": "The Discord main window is visible on screen",
        "app": "Discord"}
done = {"status": "completed", "steps_done": [], "finish_reason": "Discord is already open"}
look = {"window_title": "Discord", "all_elements": [{"id": "e1", "type": "text", "text": "Discord"}],
        "screenshot_id": "s1", "detector": "omniparser_v3"}

r = V.RuleVerifier().verify(node, done, look)
assert r["passed"] is True and r["method"] == "screen_text" and r["reason"].startswith("already_done_check"), r
assert r["semantic"] is True, r
other = {"window_title": "Visual Studio Code", "all_elements": [{"id": "e1", "type": "text", "text": "main.py"}],
         "screenshot_id": "s2", "detector": "omniparser_v3"}
r = V.RuleVerifier().verify(node, done, other)
assert r["passed"] is False, r                                        # the screen does not show it: no pass
# no last look, or the worker did not say why it finished: the old structural failure stays
assert V.RuleVerifier().verify(node, done, None)["reason"] == "no_steps_done"
assert "no_steps_done" in V.RuleVerifier().verify(node, {"status": "completed", "steps_done": []}, look)["reason"]
# inside the screen check the rule stays structural (no loop)
assert V.RuleVerifier(look_when_nothing_done=False).verify(node, done, look)["reason"] == "no_steps_done"
print("ok")
