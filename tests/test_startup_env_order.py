"""run.py loads .env (through llm) BEFORE the startup checks, so weights set only in .env are not reported as
"not set". Checks the source order; nothing is started."""
import sys
sys.path.insert(0, ".")
src = open("run.py", encoding="utf-8").read()
main = src[src.index("def main("):]
assert main.index("import llm") < main.index("print_startup_warnings()"), "startup checks run before .env is loaded"
launcher = open("Start-NELLY.ps1", encoding="utf-8").read()
assert ".venv_perf\\Scripts\\python.exe" in launcher
for package in ("langgraph", "fastapi", "uvicorn", "pydantic"):
    assert package in launcher and f"m.version('{package}')" in launcher
assert "safety_status()" in launcher
assert launcher.index("safety_status()") < launcher.index("-m uvicorn")
assert "Read-Host 'Enter your Groq API key (input is hidden)' -AsSecureString" in launcher
assert "$env:NELLY_DRY_RUN = '1'" in launcher
assert "$env:NELLY_DRY_RUN = '0'" in launcher
assert "[switch]$DryRun" in launcher and "[switch]$AllowMockLive" in launcher
assert "ALLOW RESTRICTED MOCK LIVE" in launcher and "RUN-LIVE" in launcher
assert "NELLY_ALLOW_MOCK_LIVE" in launcher and "restricted_mock_live" in launcher
assert "-AllowMockLive" in launcher and "only for the restricted Notepad development profile" in launcher
assert "Safety: MOCK - RESTRICTED DEVELOPMENT LIVE" in launcher
for variable in ("NELLY_ALLOW_MOCK_LIVE", "NELLY_MOCK_LIVE_PROFILE"):
    assert f"'{variable}'" in launcher
assert "Write-Host $env:NELLY_LLM_API_KEY" not in launcher
assert "m.version('langgraph')" in launcher and "m.version('fastapi')" in launcher
assert "GetAsync(\"$($env:NELLY_TTS_BASE_URL)/v1/models\")" in launcher or "$($env:NELLY_TTS_BASE_URL)/v1/models" in launcher
from gateway.trace import build_trace                               # noqa: E402
t = build_trace({"nodes": [{"id": "n1", "node": "x"}], "actions": [{"node_id": "n1", "action_type": "press",
                                                                     "keys": ["ctrl", "k"]}]})
assert t["nodes"][0]["actions"][0]["keys"] == ["ctrl", "k"], t["nodes"][0]
print("ok")
