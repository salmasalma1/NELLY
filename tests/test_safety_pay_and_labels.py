"""Clicks that spend money, uninstall or delete (also in Arabic) always ask; punctuation never hides a 'Send' label."""
import sys
sys.path.insert(0, ".")
from graph import safety_port as sp


def decide(label, app="Chrome"):
    return sp.MockSafety().check({"action_type": "click", "application": app,
                                  "destructive": sp.destructive_reason("click", {}, label, app=app)})


for label in ("Buy now", "Pay $500", "Place order", "Confirm purchase", "Proceed to checkout", "شراء الآن", "ادفع",
              "تأكيد الطلب", "Uninstall", "إلغاء التثبيت", "حذف", "الحذف", "Send.", "Send (Ctrl+Enter)"):
    d = decide(label)
    assert d["decision"] == "needs_user_approval" and d["always_ask"], (label, d)
for label in ("Save", "Display", "Sort order", "PayPal help", "Sender name", "Payload", "حفظ", "فتح"):
    assert decide(label)["decision"] == "approved", label

# a person's "no" is marked, so the run can stop instead of re-planning around it
sp.reset()
with sp.bind_approver(lambda p: {"granted": False}):
    d = sp.get_safety().check({"action_type": "click", "application": "Chrome", "destructive": "x"})
assert d["decision"] == "rejected" and d["denied_by_user"] is True
sp.reset()
print("OK")
