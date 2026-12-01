"""A message still in the input box is not proof that it was sent: for a "sent / appears in the chat" flag the
screen verifier ignores input-box text. Other flags still use it. Fakes only (no model)."""
import sys
sys.path.insert(0, ".")
import verifier as V                                                 # noqa: E402

MSG = "hello from nelly"
BOX = {"id": "e1", "type": "input", "text": MSG}
LINE = {"id": "e2", "type": "text", "text": MSG}


def check(flag, elements):
    look = {"window_title": "Discord", "all_elements": elements, "screenshot_id": "s1", "detector": "omniparser_v3"}
    node = {"node": "send", "flag": flag, "app": "Discord"}
    return V.ScreenVerifier(use_model=False).verify(node, {"status": "completed", "steps_done": [{"status": "success"}]}, look)


sent = f"The message '{MSG}' appears in the #general chat history"
assert V.sent_flag(sent) and V.sent_flag("الرسالة اتبعت") and not V.sent_flag("Notepad shows the text 'x'")
r = check(sent, [BOX])
assert r["passed"] is False, r                                       # only in the box: not sent
r = check(sent, [BOX, LINE])
assert r["passed"] is True and r["evidence"]["found"][MSG] == "element e2", r
r = check(f"The search box contains '{MSG}'", [BOX])                # not about sending: the box counts
assert r["passed"] is True, r
print("ok")
