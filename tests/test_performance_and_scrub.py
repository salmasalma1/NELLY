"""Per-task timings (adapted from the vision and execution code) hold no text, and run traces scrub credential-shaped values in every mode."""
import json
import sys
sys.path.insert(0, ".")
from gateway import performance as P                     # noqa: E402
from gateway.benchmark import summarize_durations        # noqa: E402
from gateway.trace import build_trace, _scrub_secrets    # noqa: E402

# 1) the recorder keeps only allow-listed metadata, and nothing when no recorder is bound
P.record_duration("llm.request", 5)                      # no recorder: silently nothing
rec = P.PerformanceRecorder("t1")
with P.bind_recorder(rec), P.component("planner"):
    P.record_duration("llm.request", 12.3, metadata={"model": "m", "prompt": "SECRET PROMPT", "provider_host": "h"})
    with P.timed("director.plan", {"attempt": 0}):
        pass
    try:
        with P.timed("node.verify"):
            raise ValueError("boom")
    except ValueError:
        pass
snap = rec.snapshot()
blob = json.dumps(snap)
assert "SECRET PROMPT" not in blob and "boom" not in blob, blob
assert snap["event_count"] == 3 and snap["summary"]["planner.llm.request"]["count"] == 1
assert snap["summary"]["planner.node.verify"]["errors"] == 1
assert snap["events"][2]["metadata"]["error_type"] == "ValueError"

s = summarize_durations([10, 20, 30])
assert s["sample_count"] == 3 and s["median_ms"] == 20 and s["p95_ms"] is None      # p95 only with >= 20 samples
assert summarize_durations([])["sample_count"] == 0

# 2) credentials are scrubbed from traces, even in full mode; ordinary text is untouched
fake_key = "sk-" + "a" * 24
assert _scrub_secrets(f"api_key={fake_key} rest") == "api_key=[credential redacted] rest"
assert _scrub_secrets({"Authorization": "Bearer abc.def", "ok": "hello"}) == \
       {"Authorization": "[credential redacted]", "ok": "hello"}
assert "ghp_" not in _scrub_secrets("token ghp_" + "b" * 30)
state = {"goal": f"use {fake_key} to log in", "task_id": "t", "nodes": [], "status": "dry_run",
         "performance": snap}
t = build_trace(state, {}, full=True)
assert fake_key not in json.dumps(t) and t["performance"]["schema"] == "nelly.performance.v1"
print("test_performance_and_scrub OK")
