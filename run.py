"""Run NELLY (text).

    python run.py "your task"      one task, then exit
    python run.py --allow-task "task"   you allow the whole task up front (never delete/send/pay); in interactive mode
                                   start the line with  allow:  instead
    python run.py --trace "task"   same, and also write runs/run_<id>.json + .html (see gateway/trace.py)
    python run.py                  interactive: type a task; type stop / exit

Ctrl+C stops the task before its next action.
"""
import os
import sys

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


def main(argv):
    trace = "--trace" in argv or os.getenv("NELLY_TRACE") == "1"
    allow = "--allow-task" in argv
    argv = [a for a in argv if a not in ("--trace", "--allow-task")]
    quiet = os.getenv("NELLY_QUIET") == "1"
    import llm                                               # loads .env first; provider host + model (never the key)
    from vision.env_check import print_startup_warnings      # F6: detector / memory (read-only, no secrets)
    print_startup_warnings()                                 # after .env is loaded, or set weights look "not set"
    for line in llm.startup_lines():
        print(line)
    session = Session(on_event=None if quiet else _progress, allow_task=allow)

    if argv:
        out = session.submit(" ".join(argv))
        print(out["text"])
        if trace and out.get("kind") == "report":
            _trace(out)
        status = out["report"]["status"]
        return {"completed": 0, "dry_run": 3}.get(status, 1)      # a dry run is not a success

    if not sys.stdin.isatty():
        print("where is the task? usage: python run.py \"your task\"")
        return 2

    print("NELLY. Type a task. 'stop' or Ctrl+C stops it, 'exit' leaves.")
    shown = None                                             # the question just printed with the report
    while True:
        question = (session.pending or {}).get("question")
        prompt = f"{question}\n> " if question and question != shown else "> "
        shown = None
        try:
            text = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        out = session.submit(text)
        if out["kind"] == "exit":
            return 0
        print(out["text"])
        shown = ((out.get("report") or {}).get("question")) if out.get("kind") == "report" else None
        if trace and out.get("kind") == "report":
            _trace(out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
