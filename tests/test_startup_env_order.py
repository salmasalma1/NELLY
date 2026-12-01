"""run.py loads .env (through llm) BEFORE the startup checks, so weights set only in .env are not reported as
"not set". Checks the source order; nothing is started."""
import sys
sys.path.insert(0, ".")
src = open("run.py", encoding="utf-8").read()
main = src[src.index("def main("):]
assert main.index("import llm") < main.index("print_startup_warnings()"), "startup checks run before .env is loaded"
from gateway.trace import build_trace                               # noqa: E402
t = build_trace({"nodes": [{"id": "n1", "node": "x"}], "actions": [{"node_id": "n1", "action_type": "press",
                                                                     "keys": ["ctrl", "k"]}]})
assert t["nodes"][0]["actions"][0]["keys"] == ["ctrl", "k"], t["nodes"][0]
print("ok")
