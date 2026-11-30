# NELLY

**A Windows desktop agent that works by looking at the screen.** You tell NELLY what you want in plain
language ("open Notepad, type this, and save it as notes.txt"). It plans the task, carries out each part
one action at a time by looking at the live screen, asks you before anything risky, and gives you an honest
report at the end.

NELLY is a graduation project built by three teams. This repository holds the **orchestrator**: the planner,
the worker loop, the safety gate and the final report (Team 2). Vision and execution come from Team 1, and
safety and storage from Team 3.

> **Project status:** in active development. The full flow runs end to end in dry run, and individual live
> steps have worked on a real Windows machine. A full live task from start to finish has not yet succeeded.
> Parts that are not finished are labelled in the code and in every report (`mock`, `interim`, `skipped`,
> `dry_run`, `fake`). They are never shown as success.

---

## What it does

- **Plans** a request into a short list of sub-goals. Each sub-goal names one app and has a condition you
  could check on the screen ("the title bar shows notes.txt").
- **Acts** on each sub-goal in a loop: look at the screen, choose one action on a real on-screen element,
  pass it through safety, do it, look again.
- **Checks** each sub-goal before moving on. When a step fails it tries again or re-plans (at most twice).
  If it is still stuck, it asks you.
- **Asks first** for anything risky. Deleting, sending, paying, submitting, installing and similar actions
  always need your approval.
- **Reports honestly.** It never says "done" for something it did not really do, and it says "checked on the
  screen" only when a check on the screen actually confirmed every step.

## How it works

```mermaid
flowchart LR
    U([Your request]) --> G[Gateway]
    G --> D[Director<br/>plans sub-goals]
    D --> PC[Plan check<br/>optional]
    PC --> DL[Delegate]
    DL --> W
    subgraph W [Worker loop, one sub-goal]
        direction LR
        P[Look<br/>Team 1 vision] --> A[Decide ONE action<br/>LLM]
        A --> S[Safety gate]
        S --> E[Execute]
        E --> P
    end
    W --> V[Verify step]
    V -->|next| DL
    V -->|failed| D
    V -->|stuck| X[Ask you]
    V -->|all done| F[Final report]
```

1. **Gateway** turns your text into a task request and detects its language. Voice input is not connected yet.
2. **Director** asks the planning model for sub-goals, validates them, and corrects itself once if the plan is
   invalid. It never falls back to a guessed plan.
3. **Plan check** (optional) asks the model whether the plan matches what you asked for.
4. **Delegate** hands one sub-goal to a worker. It does not plan or judge anything itself.
5. **Worker** looks at the screen through Team 1's vision. The model sees the most relevant elements (60 by
   default) and picks one allowed action: `click`, `double_click`, `type`, `press`, `scroll`, `open_app`,
   `focus_window` or `finish`. An element id that is not on the screen is rejected before anything runs.
6. **Safety gate** approves, blocks or asks you. It is the only path to the mouse and keyboard.
7. **Verify** decides whether the sub-goal is really finished, then routes to the next one, a re-plan, a
   question for you, or the final report.

## Safety

- **Dry run by default.** Nothing is clicked or typed unless `NELLY_LIVE_INPUT=1` is set.
- **Approvals.** You answer `y/n` in the terminal. You can allow a whole task up front with
  `--allow-task` (or start an interactive line with `allow:`). That never covers delete, send, submit, pay,
  purchase, uninstall, format or destructive keys.
- **Emergency stop.** Press Ctrl+C, type `stop`, or move the mouse into a screen corner.
- **Fails closed.** If the safety module gives an unknown answer or crashes, the action is blocked.
- **What runs is what was approved.** Each approved action is hashed, and the hash is checked again just
  before the action runs.
- **Secrets stay local.** Keys live only in `.env` (git-ignored) or environment variables and are never printed.

## Quick start

Requirements: Windows 10 or 11, Python 3, and an API key for any OpenAI-compatible model provider.

```bash
git clone https://github.com/salmasalma1/NELLY.git
cd NELLY
pip install -r requirements.txt
copy .env.example .env        # then fill in NELLY_LLM_API_KEY, NELLY_LLM_BASE_URL, NELLY_LLM_MODEL
```

```bash
python run.py "open Notepad and type hello"     # one task (dry run: nothing is really clicked)
python run.py                                   # interactive: type tasks; "stop" or Ctrl+C stops; "exit" leaves
python run.py --trace "your task"               # also writes runs/run_<id>.json and an HTML viewer
```

Real screen reading needs Team 1's vision package (`nelly_vision`, `contracts`) installed, with
`NELLY_DETECTOR_WEIGHTS` pointing at their detector weights. Without vision, NELLY uses a labelled fake
screen, and only in dry run.

When you are ready for real input, set `NELLY_LIVE_INPUT=1`. Start with harmless tasks and stay at the machine.

## Configuration

Everything is set with environment variables. The full list, with defaults, is in
[docs/ENVIRONMENT.md](docs/ENVIRONMENT.md). The ones you will use most:

| Variable | What it does |
|---|---|
| `NELLY_LLM_API_KEY`, `NELLY_LLM_BASE_URL`, `NELLY_LLM_MODEL` | The model provider, used for every model call. Keep them in `.env`. |
| `NELLY_PLAN_MODEL` | Optional stronger model, used only for planning (once per task). |
| `NELLY_LLM_MAX_TOKENS` | Upper limit on answer length. Raise it for reasoning models that otherwise cut their JSON. |
| `NELLY_LIVE_INPUT` | `1` = real mouse and keyboard. Unset = dry run. |
| `NELLY_CAPTURE` | `window` = read only the foreground window, which makes OCR much faster. |
| `NELLY_DETECTOR_WEIGHTS` | Path to Team 1's detector weights. |
| `NELLY_TOP_ELEMENTS` | How many screen elements the model sees (10 to 200, default 60). |
| `NELLY_MAX_ACTIONS` | Actions allowed per sub-goal (default 8). |
| `NELLY_SAFETY_MODULE` | Module that provides the real `check(request)` from Team 3. |

## Tools

| Command | What it answers |
|---|---|
| `python tools/time_breakdown.py` | Where does the time go, vision or model? (no clicks) |
| `python tools/llm_bench.py --list` | Which models does my provider serve? |
| `python tools/llm_bench.py --models a,b` | Which model should decide actions and which should plan? (synthetic screens) |
| `python tools/vision_check.py --target "Save"` | Does the real vision find a target and give a click point? |
| `python tools/executor_check.py` | Does the executor move the mouse and type on this machine? (no vision) |
| `python tools/test_planning.py` | Does the planner break tasks down well? |
| `python tools/run_viewer.py runs/run_X.json` | Turn a run trace into one HTML page. |

## Tests

```bash
python tests/run_all.py              # offline: no key, no network, no screen
python tests/run_without_team1.py    # the same checks on a machine without Team 1's vision package
```

Every test fakes the model and drives the real nodes and routing. A test that cannot run on a machine
(for example, when the vision package is missing) reports `SKIP` and does not count as a failure.

## Repository layout

| Path | Contents |
|---|---|
| `run.py` | Command-line entry point |
| `gateway/` | Text input, conversation session, final report, run traces |
| `reasoning.py`, `planner.py` | The planner: prompt, validation, one self-correction |
| `graph/` | LangGraph wiring, state, nodes (director, plan check, delegate, verify, escalate), the worker loop, the action decider and the safety gate |
| `vision/` | The only door to Team 1's vision: adapter, ranking, quality gate, target checks |
| `execution/` | Interim desktop executor (dry run by default) and the bridge to Team 1's executor |
| `persistence/` | Checkpoints and audit log, with secrets redacted. A local SQLite shim stands in until Team 3's store is delivered. |
| `verifier.py` | Per-step verification (rule-based; screenshot-based when a vision model is set) |
| `schemas/`, `specs/` | Shared contracts with Team 1 and Team 3 |
| `tools/`, `tests/` | Diagnostics and offline tests |
| `docs/` | Environment variable reference |

## Teams

| Team | Owns |
|---|---|
| Team 1 | Vision (screen capture, OCR, element detection, grounding) and execution |
| Team 2 | Orchestrator: planning, worker loop, safety gate integration, verification, reporting (this repository) |
| Team 3 | Safety policy (`check()`) and storage (`db_helpers`, `checkpointSaver`) |

## Known limitations

- One look at the screen takes about 12 to 30 seconds on CPU, mostly OCR. Faster options under study:
  OCR on GPU, skipping a look when the screen has not changed, and Windows UI Automation first with vision
  as fallback.
- Step verification is currently structural. A stronger check of each sub-goal's "done when" condition from
  the last look is planned.
- Team 3's safety module and store are not delivered yet. A clearly labelled mock and a local shim stand in
  for them.
- Voice input is not connected.

## Contributing

- Work on a branch and open a pull request. Nothing is pushed straight to `main`.
- Never commit `.env`, keys, screenshots, OCR text, traces (`runs/`), logs or `agent.db`.
- Keep honesty labels. A dry run is never a success.
- Use team names, not personal names, in code, commits and docs.
