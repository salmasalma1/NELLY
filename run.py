"""Run NELLY (typed text or packaged WAV input).

    python run.py "your task"      one task, then exit
    python run.py --audio input.wav --language Arabic  transcribe, then use the normal graph
    python run.py "explain this" --audio-out answer.wav  save final VoiceTut speech
    python run.py --allow-task "task"   you allow the whole task up front (never delete/send/pay); in interactive mode
                                   start the line with  allow:  instead
    python run.py --trace "task"   same, and also write runs/run_<id>.json + .html (see gateway/trace.py)
    python run.py                  interactive: type a task; type stop / exit

Ctrl+C stops the task before its next action.
"""
import os
import sys
from pathlib import Path
from contextlib import contextmanager

from gateway.session import Session


def _progress(event: dict):
    for node, update in event.items():
        print(f"  -> {node}")
        update = update if isinstance(update, dict) else {}
        if node == "director" and update.get("nodes"):             # the PLAN, as soon as the planner makes it
            print("     PLAN:")
            for n in update["nodes"]:
                print(f"       {n.get('id', '')} [{n.get('app')}] {n.get('node')}")
                print(f"           done when: {n.get('flag')}")
                for st in n.get("steps") or []:
                    print(f"           hint: {st}")
        elif node == "plan_check" and update.get("plan_verdict"):
            v = update["plan_verdict"]
            print(f"     plan check: ok={v.get('ok')} via={v.get('method')} {v.get('reason') or ''}".rstrip())


def _trace(out):
    from gateway.trace import write_trace
    paths = write_trace(out.get("state") or {}, out.get("report"))
    if "error" in paths:
        print(f"trace not written: {paths['error']}")
    else:
        print(f"trace: {paths['json']}\nviewer: {paths['html']}  (open it in a browser)")


@contextmanager
def _restricted_mock_live(enabled: bool):
    """CLI counterpart to Start-NELLY.ps1's two explicit Mock Live confirmations."""
    if not enabled:
        yield
        return
    names = ("NELLY_DRY_RUN", "NELLY_LIVE_INPUT", "NELLY_ALLOW_MOCK_LIVE", "NELLY_MOCK_LIVE_PROFILE", "NELLY_EXECUTOR")
    previous = {name: os.environ.get(name) for name in names}
    from graph import safety_port
    try:
        # Load .env through llm first, then identify the provider without enabling input.
        os.environ["NELLY_DRY_RUN"] = "1"
        os.environ["NELLY_LIVE_INPUT"] = "0"
        os.environ.pop("NELLY_ALLOW_MOCK_LIVE", None)
        os.environ.pop("NELLY_MOCK_LIVE_PROFILE", None)
        safety_port.reset()
        gate = safety_port.get_safety()
        if getattr(gate.backend, "name", "") != "mock":
            raise SystemExit("--allow-mock-live applies only when the resolved provider is MockSafety.")
        if input("Type ALLOW RESTRICTED MOCK LIVE to continue: ") != "ALLOW RESTRICTED MOCK LIVE":
            raise SystemExit("Restricted Mock Live compatibility was not confirmed.")
        if input("Type RUN-LIVE to enable actual mouse/keyboard actions: ") != "RUN-LIVE":
            raise SystemExit("Live execution was not confirmed.")
        os.environ["NELLY_DRY_RUN"] = "0"
        os.environ["NELLY_LIVE_INPUT"] = "1"
        os.environ["NELLY_ALLOW_MOCK_LIVE"] = "1"
        os.environ["NELLY_MOCK_LIVE_PROFILE"] = safety_port.MOCK_LIVE_PROFILE
        os.environ["NELLY_EXECUTOR"] = "desktop"
        from execution.executor_bridge import require
        require()
        safety_port.reset()
        gate = safety_port.get_safety()
        if getattr(gate.backend, "name", "") != "mock" or not safety_port.restricted_mock_live_enabled():
            raise SystemExit("Restricted Mock Live runtime validation failed.")
        print("Safety: MOCK - RESTRICTED DEVELOPMENT LIVE (verified Notepad window/dialog scope; existing-document edits and overwrites require approval).")
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        safety_port.reset()


def _run_session(argv, options, trace, quiet, allow):
    session = Session(on_event=None if quiet else _progress, allow_task=allow)

    def submit(text=None):
        if options["--audio"]:
            out = session.submit_audio(
                options["--audio"], language=options["--language"],
                active_project=options["--active-project"],
                active_application=options["--active-application"])
        else:
            out = session.submit(text or "")
        if options["--audio-out"] and out.get("kind") == "report":
            from gateway.voice_io import TTSError, VoiceTutTTS
            try:
                audio = VoiceTutTTS().synthesize_wav(out["text"], options["--voice-id"])
                Path(options["--audio-out"]).expanduser().resolve().write_bytes(audio)
            except TTSError as exc:
                out["audio_error"] = str(exc)
                out["state"]["audio_delivery"] = "failed"
        return out

    if argv or options["--audio"]:
        out = submit(" ".join(argv))
        print(out.get("text", ""))
        if out.get("audio_error"):
            print(f"Audio unavailable: {out['audio_error']}")
        if trace and out.get("kind") == "report":
            _trace(out)
        if out.get("kind") != "report":
            return 2
        status = out["report"]["status"]
        return {"completed": 0, "dry_run": 3}.get(status, 1)

    if not sys.stdin.isatty():
        print("where is the task? usage: python run.py \"your task\"")
        return 2

    print("NELLY. Type a task. 'stop' or Ctrl+C stops it, 'exit' leaves.")
    shown = None
    while True:
        question = (session.pending or {}).get("question")
        prompt = f"{question}\n> " if question and question != shown else "> "
        shown = None
        try:
            text = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        out = submit(text)
        if out["kind"] == "exit":
            return 0
        print(out["text"])
        shown = ((out.get("report") or {}).get("question")) if out.get("kind") == "report" else None
        if trace and out.get("kind") == "report":
            _trace(out)


def main(argv):
    trace = "--trace" in argv or os.getenv("NELLY_TRACE") == "1"
    allow = "--allow-task" in argv
    allow_mock_live = "--allow-mock-live" in argv
    argv = [a for a in argv if a not in ("--trace", "--allow-task", "--allow-mock-live")]
    options = {"--audio": None, "--language": None, "--active-project": None,
               "--active-application": None, "--audio-out": None, "--voice-id": None}
    remaining = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in options:
            if i + 1 >= len(argv):
                raise SystemExit(f"{arg} requires a value")
            options[arg] = argv[i + 1]
            i += 2
        else:
            remaining.append(arg)
            i += 1
    argv = remaining
    if options["--audio"] and argv:
        raise SystemExit("--audio cannot be combined with typed task text")
    quiet = os.getenv("NELLY_QUIET") == "1"
    import llm                                               # loads .env first; provider host + model (never the key)
    from vision.env_check import print_startup_warnings      # F6: detector / memory (read-only, no secrets)
    print_startup_warnings()                                 # after .env is loaded, or set weights look "not set"
    for line in llm.startup_lines():
        print(line)
    with _restricted_mock_live(allow_mock_live):
        return _run_session(argv, options, trace, quiet, allow)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
