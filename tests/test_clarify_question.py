"""Planner questions: app-internal codes a model may invent (Discord <#id>, <@id>, <@&id>, emoji ids) never reach
the user, and the prompt tells the planner not to ask about typos or names the worker can find. No model call."""
import sys
sys.path.insert(0, ".")
import reasoning as R                                                # noqa: E402

q = R.clean_question("هل تقصد كتابة الرسالة في قناة <#1525613843114364988> داخل سيرفر Ooma's Basement؟")
assert "<#" not in q and "1525613843114364988" not in q and q.endswith("Basement؟"), q
assert R.clean_question("Send to <@!123456789012> or <@&98765432101> ?") == "Send to or?"
assert R.clean_question("Which file: report.txt or report2.txt?") == "Which file: report.txt or report2.txt?"
p = R.SYSTEM if hasattr(R, "SYSTEM") else open("reasoning.py", encoding="utf-8").read()
assert "ingenral" in p and "language of the INSTRUCTIONS" in p and "never invent ids" in p
print("ok")
