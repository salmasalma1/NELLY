"""'allow:' covers one task only, and a run the user refused is reported as refused, not as a question."""
import os
import sys
sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
from gateway.report import final_report, render, screen_checked
from gateway.session import Session

s = Session(graph=object(), approver=None)
s.allow_task, s.pending = True, {"goal": "g", "question": "q"}           # an allowed task is waiting for an answer
s.submit("stop")
assert s.pending is None and s.allow_task is False, "the next task must not inherit the permission"

for lang, word in (("en", "you said no"), ("ar", "ما وافقتش")):
    r = final_report({"status": "denied", "language": lang, "requires_user": False, "nodes": [{"node": "A"}]})
    assert r["status"] == "denied" and not r["needs_user"] and r["question"] is None and word in render(r), r

two = [{"node": "Same"}, {"node": "Same"}]
ok = {"node": "Same", "passed": True, "semantic": True}
assert screen_checked({"nodes": two, "verifications": [{**ok, "idx": 0}, {**ok, "idx": 1}]})
assert not screen_checked({"nodes": two, "verifications": [{**ok, "idx": 0}]}), "only one of the two was checked"
print("OK")
