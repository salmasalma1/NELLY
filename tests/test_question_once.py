"""A stop question is shown once: the headline does not repeat it, and the interactive prompt does not print it
again right after the report. No model, no screen."""
import sys
sys.path.insert(0, ".")
from gateway.report import final_report, render                    # noqa: E402

Q = "Which server: Ooma's Basement or Ooma 2?"
for lang in ("en", "ar"):
    rep = final_report({"status": "escalated", "language": lang, "escalation": {"reason": f"need your input: {Q}"},
                        "nodes": []})
    text = render(rep)
    assert rep["question"] == Q and text.count(Q) == 1, text
rep = final_report({"status": "escalated", "language": "en", "escalation": {"reason": "stuck: x"}, "nodes": []})
assert render(rep).count("stuck: x") == 1, render(rep)            # the standard retry question carries the reason
rep = final_report({"status": "failed", "language": "en", "error": "boom", "nodes": []})
assert "boom" in rep["headline"]                                   # other statuses keep the reason in the headline
src = open("run.py", encoding="utf-8").read()
assert "question != shown" in src
print("ok")
