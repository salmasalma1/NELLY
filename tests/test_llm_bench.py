"""tools/llm_bench.py scores answers and suggests models; fake calls only (no key, no network). The key is never printed."""
import io
import json
import os
import sys
from contextlib import redirect_stdout
sys.path.insert(0, ".")
SECRET = "sk-test-NOT-A-REAL-KEY-123"
os.environ["NELLY_LLM_API_KEY"] = SECRET
os.environ["NELLY_LLM_BASE_URL"] = "https://llm.example.test/v1"
import llm                                                          # noqa: E402
from tools import llm_bench as B                                    # noqa: E402

GOOD_DECIDER = {"save_button": {"action": "click", "element_id": "e6"},
                "type_text": {"action": "type", "element_id": "e2", "text": "Hello  NELLY, 2026!"},
                "finish_when_done": {"action": "finish"},
                "target_not_listed": {"action": "scroll", "element_id": "e1", "direction": "down"}}
GOOD_PLAN = [{"node": "Notepad: type and save the note", "app": "Notepad", "worker": "native",
              "flag": "the title bar shows notes.txt",
              "steps": ["open Notepad", "type Hello  NELLY, 2026!", "save as D:\\\\nelly\\\\notes.txt"]},
             {"node": "File Explorer: open D:\\\\nelly", "app": "File Explorer", "worker": "native",
              "flag": "the address bar shows D:\\\\nelly", "steps": ["open the folder D:\\\\nelly"]}]


def case_of(messages):
    u = messages[-1]["content"]
    for c in B.DECIDER_CASES:
        if f"Sub-goal: {c['node']}" in u and str(c["history"] or "nothing yet") in u:
            return "decider", c["name"]
    return "planner", "asks_when_unclear" if "Send the file" in u else "verbatim_two_apps"


def make_call(model_behaviour):
    def call(model, messages, temperature):
        role, name = case_of(messages)
        b = model_behaviour[model]
        secs = b["secs"]
        if b.get("error"):
            raise llm.LLMError("status", "LLM: provider error (HTTP 404) at llm.example.test")
        if b.get("cut") and role == "decider":
            return {"text": '{"action": "click", "elem', "seconds": secs, "finish": "length",
                    "reasoning_tokens": 900}
        if role == "decider":
            ans = dict(GOOD_DECIDER[name])
            if b.get("wrong") and name == "save_button":
                ans["element_id"] = "e5"                            # Cancel instead of Save
            return {"text": json.dumps(ans), "seconds": secs, "finish": "stop", "reasoning_tokens": None}
        if name == "asks_when_unclear":
            return {"text": '{"clarify": "Which file, and to whom?"}', "seconds": secs * 3, "finish": "stop"}
        plan = json.loads(json.dumps(GOOD_PLAN).replace("Hello  NELLY", "Hello NELLY") if b.get("fix_text")
                          else json.dumps(GOOD_PLAN))
        return {"text": json.dumps(plan), "seconds": secs * 3, "finish": "stop"}
    return call


# the decider cases build real prompts from the agent's own SYSTEM_LOOP and to_prompt (a top-60-sized list)
msgs = B.decider_messages(B.DECIDER_CASES[0])
assert "hands of a Windows desktop agent" in msgs[0]["content"] and msgs[1]["content"].count("\ne") >= 50
assert "planner of NELLY" in B.planner_messages(B.PLANNER_CASES[0])[0]["content"]

behaviour = {"fast-good": {"secs": 0.8}, "faster-wrong": {"secs": 0.4, "wrong": True},
             "slow-good": {"secs": 3.0}, "cut-reasoner": {"secs": 0.5, "cut": True},
             "missing": {"secs": 0.1, "error": True}, "text-fixer": {"secs": 0.2, "fix_text": True}}
buf = io.StringIO()
with redirect_stdout(buf):
    res = B.bench(list(behaviour), ["decider", "planner"], 2, call=make_call(behaviour))
out = buf.getvalue()
assert SECRET not in out

assert res["fast-good"]["decider"]["correct"] == 8 and res["fast-good"]["decider"]["cut"] == 0
assert res["faster-wrong"]["decider"]["failed_cases"] == ["save_button"]
assert res["cut-reasoner"]["decider"]["cut"] == 8 and res["cut-reasoner"]["decider"]["json_ok"] == 0
assert res["cut-reasoner"]["decider"]["reasoning_tokens_median"] == 900
assert res["missing"]["decider"]["calls"] == 0 and len(res["missing"]["decider"]["errors"]) == 1   # stops at once
assert "verbatim_two_apps" in res["text-fixer"]["planner"]["failed_cases"]       # corrected the user's text
assert res["fast-good"]["planner"]["correct"] == 4

rec = B.recommend(res)
assert rec == {"decider": "text-fixer", "planner": "faster-wrong"}, rec   # fastest CLEAN one per role (each role apart)
# --show-wrong prints the wrong answer, with a double space made visible
buf = io.StringIO()
with redirect_stdout(buf):
    B.bench(["text-fixer"], ["planner"], 1, call=make_call(behaviour), show_wrong=True)
w = buf.getvalue()
assert "wrong verbatim_two_apps:" in w and SECRET not in w
assert B._visible("Hello  NELLY") == "Hello\u00b7\u00b7NELLY"
print("ok scoring and suggestion")

# --list: sorted ids; provider errors become LLMError without the provider's text
class M:
    def __init__(self, i): self.id = i
class FakeClient:
    class models:
        @staticmethod
        def list(): return [M("qwen3.8-max"), M("glm-5.2"), M("deepseek-v4-pro")]
assert B.list_models(FakeClient()) == ["deepseek-v4-pro", "glm-5.2", "qwen3.8-max"]
print("ok list")

# no key: main says skipped and returns 1, without network
os.environ["NELLY_LLM_API_KEY"] = ""
buf = io.StringIO()
with redirect_stdout(buf):
    assert B.main(["--list"]) == 1
assert "skipped" in buf.getvalue()
print("OK")
