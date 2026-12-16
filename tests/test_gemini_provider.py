"""Gemini through its OpenAI-compatible API, with the REAL openai client against a local fake server
(tests/fake_gemini.py): no key, no network, no credits. It proves how NELLY reacts to Gemini-shaped answers;
it does not prove that a live Gemini call works."""
import os
import sys
sys.path[:0] = [".", os.path.dirname(os.path.abspath(__file__))]
os.environ.update(NELLY_PERSIST="0", NELLY_DRY_RUN="1", PYTHON_DOTENV_DISABLED="1", NELLY_LLM_RETRIES="0")
for k in ("NELLY_LLM_REASONING_EFFORT", "NELLY_LLM_MAX_TOKENS", "NELLY_PLAN_MODEL", "NELLY_PLAN_REASONING_EFFORT"):
    os.environ.pop(k, None)
try:
    import openai                                                       # noqa: F401
except ImportError:
    print("SKIP test_gemini_provider.py: openai is not installed")
    sys.exit(0)
import llm                                                              # noqa: E402
from fake_gemini import GOOD_KEY, FakeGemini                            # noqa: E402

# 1) settings: quotes are removed, the native address becomes the OpenAI-compatible one, other providers are untouched
os.environ.update(NELLY_LLM_API_KEY=' "k-1" ', NELLY_LLM_MODEL="'gemini-3-flash'",
                  NELLY_LLM_BASE_URL="https://generativelanguage.googleapis.com/v1beta")
s = llm.provider_settings()
assert (s["key"], s["model"], s["base_url"]) == ("k-1", "gemini-3-flash", llm.GEMINI_BASE_URL), s["base_url"]
assert any("native address" in x for x in llm.startup_lines()) and "k-1" not in str(llm.startup_lines())
os.environ["NELLY_LLM_BASE_URL"] = "https://api.example.test/v1"
assert llm.provider_settings()["base_url"] == "https://api.example.test/v1"

# 2) parameters per model, on the real Gemini host name; any other host gets exactly what was asked
G = llm.GEMINI_BASE_URL


def opts(model, effort=None, base=G):
    return llm.request_options(model, base, 0.2, effort)


assert opts("gemini-2.5-flash") == {"temperature": 0.2}
assert opts("gemini-3-flash-preview") == opts("models/gemini-3.8-flash") == opts("gemini-flash-latest") == {}
assert opts("gemini-2.5-flash", "none")["reasoning_effort"] == "none"
for model, effort in (("gemini-2.5-pro", "none"), ("gemini-3.1-pro-preview", "none"), ("gemini-3-flash", "minimal")):
    assert opts(model, effort)["reasoning_effort"] == "low", model
assert opts("gemini-3-flash", "high") == {"reasoning_effort": "high"}
assert opts("gemini-3-flash", "minimal", "https://api.example.test/v1") == {"temperature": 0.2,
                                                                            "reasoning_effort": "minimal"}

# 3) the whole path over HTTP. The fake server has a local address, so the generic handling is what is tested here
g = FakeGemini()


def call(key=GOOD_KEY, model="gemini-3-flash-preview", rules=(), answer='{"ok": true}', url=None, **kw):
    """-> (result or LLMError, requests sent)"""
    os.environ.update(NELLY_LLM_API_KEY=key, NELLY_LLM_BASE_URL=url or g.url, NELLY_LLM_MODEL=model)
    g.rules, g.answer = list(rules), answer
    n = len(g.requests)
    try:
        out = llm.chat_json("system", "private prompt", **kw)
    except (llm.LLMError, ValueError) as e:
        out = e
    return out, g.requests[n:]


def refuses(name, says=True):
    text = f"Invalid {name}: x. Valid values are: high, low" if says else "Request contains an invalid argument."
    return lambda body: g.error(400, text, "INVALID_ARGUMENT") if name in body else None


out, sent = call()
assert out == {"ok": True} and sent[0]["path"].endswith("/v1beta/openai/chat/completions") and len(sent) == 1
assert set(sent[0]["body"]) == {"model", "messages", "temperature"}, "no tools, no response_format, nothing unexpected"

# a wrong key is HTTP 400 at Gemini: one request, reported as a key problem, and neither key nor prompt is repeated
out, sent = call(key="AIza-wrong-SECRET")
assert out.kind == "auth" and "NELLY_LLM_API_KEY" in str(out) and len(sent) == 1, out
assert "SECRET" not in str(out) and "private" not in str(out) and "Bearer" not in repr(out)
assert call(key=f'"{GOOD_KEY}"')[0] == {"ok": True}, "quotes around the key do not break it"

# a refused parameter, named or not: asked again without it, and NOT sent the next time
for name, says, kw in (("reasoning_effort", True, {"effort": "high"}), ("temperature", True, {}),
                       ("reasoning_effort", False, {"effort": "high"}), ("temperature", False, {})):
    llm._refused.clear()
    out, sent = call(rules=[refuses(name, says)], **kw)
    assert out == {"ok": True} and len(sent) == 2 and name not in sent[1]["body"], (name, says, out, len(sent))
    out, sent = call(rules=[refuses(name, says)], **kw)
    assert out == {"ok": True} and len(sent) == 1, (name, "must be remembered")
llm._refused.clear()

# a 400 that no optional parameter explains ends with a clear error, after a bounded number of tries, and nothing is
# remembered from it
out, sent = call(rules=[lambda b: g.error(400, "Request contains an invalid argument. SECRET", "INVALID_ARGUMENT")],
                 effort="high")
assert out.kind == "bad_request" and "HTTP 400" in str(out) and "SECRET" not in str(out) and len(sent) == 3, out
assert not llm._refused
out, sent = call(rules=[lambda b: g.error(400, "User location is not supported for the API use.", "FAILED_PRECONDITION")])
assert "location" in str(out) and len(sent) == 1, out

# wrong model or address
out, _ = call(model="qwen-something")
assert out.kind == "not_found" and "NELLY_LLM_MODEL" in str(out), out
assert call(url=g.url.replace("openai/", ""))[0].kind == "not_found"

# an empty or blocked answer is re-asked WITHOUT an empty message (which Gemini refuses), then fails cleanly
for answer in ("", None):
    out, sent = call(answer=answer)
    assert isinstance(out, ValueError) and len(sent) == 2, out
    assert all(m["content"] for r in sent for m in r["body"]["messages"])

# 4) on the real Gemini host the built-in Qwen model is never sent
os.environ.update(NELLY_LLM_API_KEY="k", NELLY_LLM_BASE_URL=G)
os.environ.pop("NELLY_LLM_MODEL")
try:
    llm.chat_json("s", "u")
    raise AssertionError("must stop before sending")
except llm.LLMError as e:
    assert e.kind == "config" and "NELLY_LLM_MODEL" in str(e)

# 5) every component goes through the same settings: planner, worker, plan check, both verifiers, bench
import verifier as V                                                    # noqa: E402
from graph.action_decider import decide_next                            # noqa: E402
from graph.nodes.plan_check import check_plan                           # noqa: E402
from reasoning import PlanError, QwenProvider                           # noqa: E402
sys.path.insert(0, "tools")
import llm_bench                                                        # noqa: E402
call()
seen = len(g.requests)
g.answer = '[{"node": "Notepad: open", "app": "Notepad", "flag": "Notepad is open", "steps": ["open it"]}]'
assert QwenProvider().plan("open notepad")[0]["app"] == "Notepad"
g.answer = '{"ok": true, "passed": true, "confidence": 0.9, "action": "finish", "why": "x"}'
assert check_plan("g", [{"node": "A"}])["method"] == "llm"
assert decide_next("Notepad", "n", "f", [], [], {"elements": []})["action"] == "finish"
assert V.ScreenVerifier()._ask_model("f", {}, {"elements": []})["passed"]
assert llm_bench.real_call("gemini-3-flash-preview", [{"role": "user", "content": "x"}], 0.0)["text"]
assert len(g.requests) == seen + 5 and {r["body"]["model"] for r in g.requests[seen:]} == {"gemini-3-flash-preview"}
os.environ["NELLY_LLM_API_KEY"] = "wrong"
try:
    QwenProvider().plan("open notepad")
    raise AssertionError("planner must fail")
except PlanError as e:
    assert "rejected the key" in str(e)
g.close()
print("OK")
