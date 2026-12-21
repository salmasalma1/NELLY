"""The requests the worker builds and the results both executors and the router return match schemas 03 and 04."""
import json
import os
import sys
sys.path.insert(0, ".")
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1")
os.environ.pop("NELLY_LIVE_INPUT", None)
try:
    from jsonschema import Draft202012Validator
except ImportError:
    print("SKIP test_execution_contracts.py: jsonschema is not installed")
    sys.exit(0)
import graph.subgraphs.app_subgraph as A                                # noqa: E402
from execution import desktop_adapter, executor_bridge, router          # noqa: E402
from graph import control                                               # noqa: E402
from graph.action_decider import ALLOWED                                # noqa: E402

control.reset()


def schema(name):
    with open(os.path.join("schemas", "vision", name), encoding="utf-8") as f:
        s = json.load(f)
    Draft202012Validator.check_schema(s)
    return Draft202012Validator(s)


REQ, RES = schema("03_ExecutionRequest.schema.json"), schema("04_ExecutionResult.schema.json")


def ok(validator, obj, what):
    json.dumps(obj)
    errs = [e.message for e in validator.iter_errors(obj)]
    assert not errs, (what, errs)


el = {"id": "e1", "stable_id": "s-1", "text": "Delete", "type": "button", "bbox_norm": [.1, .1, .2, .2]}
PARAMS = {"type": {"text": "hi"}, "press": {"keys": ["delete"]}, "scroll": {"direction": "down", "amount": 3},
          "open_app": {"app": "Notepad"}, "save_file": {"path": "x"}, "create_folder": {"path": "x"}}
requests = []
for action in ALLOWED:
    for element, obs in ((el, "shot-1"), ({}, None)):
        r = A._build_request({"action": action, "params": PARAMS.get(action, {}), "element": element,
                              "observation_id": obs}, "Notepad", "t1")
        r["execution_mode"] = "dry_run"
        ok(REQ, r, action)
        requests.append(r)
assert any("destructive" in r for r in requests) and any("destructive" not in r for r in requests)
# the schemas still refuse what nobody sends
assert list(REQ.iter_errors({**requests[0], "surprise": 1})) and list(REQ.iter_errors({**requests[0], "strategy": "x"}))
assert list(RES.iter_errors({"action_id": "a", "task_id": "t", "status": "great", "verification_status": "verified"}))

for r in requests:
    ok(RES, desktop_adapter.execute(r), ("interim", r["action_type"]))
    ok(RES, executor_bridge.execute(r), ("bridge", r["action_type"]))          # without vision: executor_unavailable
    ok(RES, router.execute({**r, "strategy": "browser_adapter"}, {}), ("router refusal", r["action_type"]))
control.cancel()
ok(RES, desktop_adapter.execute(requests[0]), "cancelled")
control.reset()
A.HAS_ADAPTER = False
out = A._act(requests[0])
assert out["status"] == "unexecuted"
ok(RES, out, "no executor")
print("OK")
