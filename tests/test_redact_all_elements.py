"""Screen text never reaches the store: not from `elements`, and not from the full list `all_elements` either."""
import json
import sys
sys.path.insert(0, ".")
from persistence.redact import MASK, redact

el = {"id": "e1", "type": "text", "text": "my bank balance", "bbox_norm": [0, 0, 1, 1]}
ctx = {"elements": [el], "all_elements": [el], "screenshot_id": "s"}
state = {"grounding": ctx, "last_sub_result": {"last_vision_result": ctx}, "sub_results": [{"last_vision_result": ctx}]}
out = redact(state)
assert "bank balance" not in json.dumps(out)
assert out["grounding"]["all_elements"][0] == {**el, "text": MASK}, "ids, types and boxes stay"
assert el["text"] == "my bank balance", "the input is not modified"
print("OK")
