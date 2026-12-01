"""Reasoning effort: the decider uses NELLY_LLM_REASONING_EFFORT, the planner NELLY_PLAN_REASONING_EFFORT
(never the decider's); a provider that refuses the setting is asked again without it. Fake openai module only."""
import os
import sys
import types
sys.path.insert(0, ".")
os.environ["NELLY_LLM_API_KEY"] = "sk-test-not-a-real-key-0000"
os.environ["NELLY_LLM_BASE_URL"] = "https://llm.example.test/v1"
os.environ.pop("NELLY_LLM_MODEL", None)

calls = []
class BadRequestError(Exception):
    pass
class _Completions:
    refuse = False
    def create(self, **kw):
        calls.append(kw)
        if _Completions.refuse and "reasoning_effort" in kw:
            raise BadRequestError("unknown parameter")
        msg = types.SimpleNamespace(content='{"ok": true}')
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason="stop")])
class OpenAI:
    def __init__(self, **kw):
        self.chat = types.SimpleNamespace(completions=_Completions())
sys.modules["openai"] = types.SimpleNamespace(OpenAI=OpenAI, BadRequestError=BadRequestError)

import llm                                                             # noqa: E402

assert llm.reasoning_effort("LOW") == "low" and llm.reasoning_effort("") is None
assert llm.reasoning_effort("turbo") is None                           # unknown values are ignored
os.environ["NELLY_LLM_REASONING_EFFORT"] = "minimal"
assert llm.reasoning_effort() == "minimal" and llm.reasoning_effort("") is None

# decider path: env effort sent
llm.chat_json("sys", "user")
assert calls[-1]["reasoning_effort"] == "minimal"
# planner path: its own setting; empty = provider default, never the decider's "minimal"
llm.chat_json("sys", "user", effort="")
assert "reasoning_effort" not in calls[-1]
llm.chat_json("sys", "user", effort="high")
assert calls[-1]["reasoning_effort"] == "high"
# provider refuses the parameter: one retry without it, the answer still arrives
_Completions.refuse = True
n = len(calls)
assert llm.chat_json("sys", "user") == {"ok": True}
assert len(calls) == n + 2 and "reasoning_effort" in calls[n] and "reasoning_effort" not in calls[n + 1]
_Completions.refuse = False

# the planner passes NELLY_PLAN_REASONING_EFFORT
import reasoning                                                       # noqa: E402
seen = {}
def fake_chat_json(system, user, **kw):
    seen.update(kw)
    return [{"node": "Notepad: open it", "app": "Notepad", "worker": "native", "flag": "Notepad is open",
             "steps": ["open Notepad"]}]
llm.chat_json = fake_chat_json
os.environ["NELLY_PLAN_REASONING_EFFORT"] = "medium"
reasoning.QwenProvider().plan("open notepad")
assert seen["effort"] == "medium"
os.environ.pop("NELLY_PLAN_REASONING_EFFORT")
reasoning.QwenProvider().plan("open notepad")
assert seen["effort"] == ""                                            # provider default for planning
os.environ.pop("NELLY_LLM_REASONING_EFFORT")
print("test_reasoning_effort OK")
