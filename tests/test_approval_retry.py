"""A "yes" to delete or send is reused for a retry only when the request says exactly WHAT it acts on. Before, a Delete
key press that did not go through reused the approval even if another file was selected by then."""
import sys
sys.path.insert(0, ".")
from graph import safety_port as S

asked = []


def ask(p):
    asked.append(p)
    return {"granted": True, "scope": "once"}


def req(action, destructive=None, **kw):
    r = {"action_id": "1", "task_id": "t", "action_type": action, "application": "File Explorer", "parameters": {}, **kw}
    return {**r, "destructive": destructive} if destructive else r


def asks(*requests):
    S.reset()
    asked.clear()
    with S.bind_approver(ask):
        assert all(S.get_safety().check(r)["decision"] == "approved" for r in requests)
    return len(asked)


delete = req("press", "presses the Delete key", parameters={"keys": ["delete"]})
assert asks(delete, delete) == 2, "the selection may have changed: ask again"
by_number = req("click", "clicks 'Delete'", target_element_id="e3")
assert asks(by_number, by_number) == 2, "e3 can be another element after a new look"
known = req("click", "clicks 'Delete'", target_element_id="e3", target_stable_id="abc")
assert asks(known, {**known, "target_element_id": "e7"}) == 1, "the very same control: one question is enough"
assert asks(known, {**known, "target_stable_id": "other"}) == 2
harmless = req("open_app", application="Some App", parameters={"app": "Some App"})
assert asks(harmless, harmless) == 1, "a retry of a harmless action does not ask twice"
S.reset()
print("OK")
