"""Offline checks: no API key, no network, no screen. Run from the repo root:

    python tests/run_all.py

Each script fakes the model (llm.chat_json) and drives the REAL nodes and routing functions.

A script that cannot run on this machine (for example: the vision package is not installed) prints a last
line starting with "SKIP" and exits 0. It is counted as skipped, shown in the summary, and does not fail the run.
To check a machine without the vision package, run: python tests/run_without_vision.py
"""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                         # the repo root, wherever this is started from


def classify(returncode: int, stdout: str) -> str:
    """pass | skip | fail, from a test script's exit code and its last line of output."""
    last = stdout.strip().splitlines()[-1] if stdout.strip() else ""
    if returncode == 0 and last.startswith("SKIP"):
        return "skip"
    low = last.strip().lower()
    if returncode == 0 and ("OK" in last or low == "ok" or low.startswith("ok ")):   # some scripts print "ok ..."
        return "pass"
    return "fail"


def main() -> int:
    counts = {"pass": 0, "skip": 0, "fail": 0}
    # the repo root on PYTHONPATH: a script under tests/ can import gateway, graph, vision ... like run.py does
    pythonpath = os.pathsep.join(p for p in (ROOT, os.environ.get("PYTHONPATH")) if p)
    # PYTHON_DOTENV_DISABLED: llm.py / verifier.py call load_dotenv() on import; the developer's real .env
    # (keys, NELLY_PLAN_CHECK, NELLY_VERIFIER ...) must not leak into offline checks
    env = {**os.environ, "NELLY_DRY_RUN": "1", "PYTHONPATH": pythonpath, "PYTHON_DOTENV_DISABLED": "1"}
    for name in sorted(f for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py")):
        r = subprocess.run([sys.executable, os.path.join(HERE, name)], cwd=ROOT, env=env, capture_output=True, text=True)
        kind = classify(r.returncode, r.stdout)
        counts[kind] += 1
        if kind == "skip":
            print(r.stdout.strip().splitlines()[-1])
        else:
            print(("PASS " if kind == "pass" else "FAIL ") + name)
        if kind == "fail":
            print((r.stdout + r.stderr)[-1500:])
    print(f"{counts['pass']} passed, {counts['skip']} skipped, {counts['fail']} failed")
    return 0 if counts["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
