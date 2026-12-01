"""ScreenVerifier: a sub-goal is verified from the worker's LAST look (window title + element texts), no picture is
sent. Concrete flag terms found -> passed with evidence; missing -> not passed (or one text-only model call);
fake or missing looks never count; the default verifier is this one. Fake model only."""
import os
import sys
sys.path.insert(0, ".")
import llm                                                            # noqa: E402
import verifier as V                                                  # noqa: E402

os.environ.pop("NELLY_VERIFIER", None)
assert isinstance(V.get_verifier(), V.ScreenVerifier)                 # default: no picture is sent
os.environ["NELLY_VERIFIER"] = "vlm"; assert isinstance(V.get_verifier(), V.VLMVerifier)
os.environ["NELLY_VERIFIER"] = "rule"; assert isinstance(V.get_verifier(), V.RuleVerifier)
os.environ.pop("NELLY_VERIFIER")

assert V.flag_terms('the title bar shows notes.txt') == ["notes.txt"]
assert V.flag_terms('the text area shows "Hello NELLY"') == ["Hello NELLY"]
assert V.flag_terms("address bar shows C:\\Users\\x\\Reports") == ["Reports"]
assert V.flag_terms("Calculator shows 500") == ["500"] and V.flag_terms("Notepad is open") == []

node = {"node": "Notepad: save as notes.txt", "flag": "the title bar shows notes.txt", "steps": ["save"]}
done = {"status": "completed", "steps_done": [{"target": {"element_id": "e2"}, "execution": {"action_type": "type"}}]}
look = {"screenshot_id": "s9", "window_title": "notes.txt - Notepad", "detector": "omniparser_v3",
        "elements": [{"id": "e1", "text": "File"}], "all_elements": [{"id": "e1", "text": "File"},
                                                                     {"id": "e7", "text": "Ln 1, Col 6"}]}
calls = []
def fake_chat(system, user, **k):
    calls.append(user)
    return {"passed": True, "confidence": 0.9, "reason": "the window shows it", "evidence": "window title"}
llm.chat_json = fake_chat
llm.available = lambda: True

sv = V.ScreenVerifier()
v = sv.verify(node, done, look)
assert v["passed"] and v["semantic"] and v["method"] == "screen_text", v
assert v["evidence"]["found"] == {"notes.txt": "window title"} and calls == []   # no model call needed

# Arabic file name in an element, with letter variants
v = sv.verify({**node, "flag": "the list shows ملاحظة.txt"}, done,
              {**look, "window_title": "Documents", "all_elements": [{"id": "e3", "text": "ملاحظه.txt"}]})
assert not v["passed"] or v["evidence"]                                # ة vs ه are not unified: model decides
# missing term: one text-only model call, never an image
calls.clear()
v = sv.verify({**node, "flag": "the title bar shows report.txt"}, done, look)
assert len(calls) == 1 and "image" not in calls[0] and "Screen after the step" in calls[0]
assert "notes.txt - Notepad" in calls[0]                                # the screen text was given as text
# without a model, a missing term fails honestly
v2 = V.ScreenVerifier(use_model=False).verify({**node, "flag": "the title bar shows report.txt"}, done, look)
assert not v2["passed"] and "report.txt" in v2["reason"]
# a low-confidence model answer does not pass
llm.chat_json = lambda s, u, **k: {"passed": True, "confidence": 0.3, "reason": "maybe"}
assert not sv.verify({**node, "flag": "Notepad is open"}, done, look)["passed"]

# never counts: the worker did not finish, a fake screen, no look at all
assert not sv.verify(node, {**done, "status": "failed"}, look)["passed"]
fake = {**look, "detector": "fake", "screenshot_id": "fake-screenshot"}
r = sv.verify(node, done, fake)
assert r["semantic"] is False and "last_look_is_fake" in r["reason"], r
r = sv.verify(node, done, None)
assert r["semantic"] is False and "no_last_look" in r["reason"], r
print("test_screen_verifier OK")
