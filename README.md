# NELLY

**An intelligent multi-agent assistant that lets people with motor and visual impairments command their
computer through natural language.** NELLY perceives the screen, orchestrates complex tasks, and executes
them autonomously, with rigorous verification and human-in-the-loop safety at every step.

> "Open Notepad, type my note, and save it as notes.txt"
> NELLY plans it, opens the app, finds the right controls on the screen, types, saves, checks the result,
> and tells you exactly what happened.

> **Project status:** graduation project in active development. The full flow runs end to end in dry run, and
> individual live steps have worked on a real Windows machine. A complete live task has not succeeded yet.
> Every unfinished part is labelled in the code and in every report (`mock`, `interim`, `skipped`,
> `dry_run`, `fake`) and is never shown as success. The [component status](#component-status) table shows
> what is built and what is next.

---

## Why NELLY

Using a computer means pointing, clicking and reading small text. For someone who cannot use a mouse
comfortably, or cannot see the screen clearly, every task becomes a barrier. NELLY removes that barrier:
you say what you want, and the assistant does the pointing, clicking and reading for you. It stays honest
and under your control. It asks before anything risky, you can stop it at any moment, and it never claims a
task is finished unless it really is.

## The system at a glance

NELLY is built by three teams around one loop: **Plan → Delegate → Perceive → Act → Verify → Report.**

```mermaid
flowchart TB
    U([User: text now, voice later]) --> GW[Gateway<br/>session · task id · stop]

    subgraph T2 [Team 2: orchestrator and brain]
        GW --> DIR[Director / Planner<br/>LLM: request → sub-goals]
        DIR --> PC[Plan check<br/>optional LLM review]
        PC --> DEL[Delegator<br/>carrier only, no LLM]
        VER[Verify step] -->|next sub-goal| DEL
        VER -->|failed, max 2| DIR
        VER -->|stuck| ESC[Escalate<br/>ask the user]
        VER -->|all done| FIN[Finalize<br/>honest report]
    end

    subgraph WK [Worker: one per sub-goal]
        P1[1 · Perceive] --> P2[2 · Decide ONE action<br/>LLM + element id]
        P2 --> P3[3 · Safety port]
        P3 --> P4[4 · Execute]
        P4 --> P1
    end

    DEL --> P1
    P4 --> VER

    subgraph T1 [Team 1: vision and execution]
        VIS[Perception pipeline<br/>UIA · OCR · YOLO · VLM]
        EXE[Execution adapter<br/>click point · window check]
    end

    subgraph T3 [Team 3: safety and data]
        SAF[Safety / Dispatcher<br/>risk · approval · audit]
        DB[(Database<br/>checkpoints · audit log)]
    end

    P1 <--> VIS
    P3 <--> SAF
    P4 <--> EXE
    VER -. checkpoint .-> DB
    FIN --> R([Report to the user])
```

## Perception: how NELLY understands the screen

NELLY uses a **hybrid adaptive perception pipeline**: it tries the fastest reliable source first and falls
back to heavier ones only when needed. Whatever the source, the result is one structured description of the
screen, so the planner and the worker never care where it came from.

```mermaid
flowchart TB
    CMD([User command + desktop screenshot]) --> CAP[1 · Screen capture<br/>whole screen or foreground window]
    CAP --> UIA{2 · Windows UI Automation<br/>names · roles · bounds<br/>found and confident?}
    UIA -->|yes| REP
    UIA -->|no| HV
    subgraph HV [3 · Hybrid vision]
        OCR[OCR<br/>PaddleOCR: text] --> FUS
        YOLO[Object detection<br/>custom UI YOLO: icons and controls] --> FUS
        FUS[4 · Fusion and grounding<br/>merge text and boxes · match targets · resolve coordinates]
    end
    HV --> CONF{Confident?}
    CONF -->|yes| REP
    CONF -->|no| VLM[5 · VLM fallback<br/>ambiguous cases]
    VLM --> REP
    REP[6 · Structured screen<br/>elements · labels · boxes · confidence · source · clickable]
    REP --> ACT[7 · Planner → safety → executor]
    ACT --> PV[8 · Post-action verification]
```

| Stage | What it does | Status |
|---|---|---|
| Screen capture | Whole screen, or only the foreground window (`NELLY_CAPTURE=window`, much faster OCR) | Built |
| Windows UI Automation | Reads control names, roles and positions straight from Windows, in milliseconds | Planned (needs agreement with Team 1; not measured yet) |
| OCR | Reads the text on the screen (PaddleOCR) | Built (slow on CPU: 12 to 30 s per look) |
| Object detection | Finds icons and controls with a custom YOLO model trained on UI | Built; a new UI detector is being integrated and compared with the old one |
| Fusion and grounding | Merges text and boxes into elements, finds the target, gives the click point (Team 1's coordinate manager) | Built |
| Quality gate | Rejects stale, unclear or low-quality looks before anything is clicked | Built |
| VLM fallback | A vision-language model handles ambiguous screens | In Team 1's interface, off by default so screenshots stay on the machine |
| Structured screen | One shape for every source: ScreenObservation (contract 0.3) | Built |

The worker shows the model only the elements most relevant to the current goal (60 by default), each with a
stable id. The model must answer with one of those ids, so it can never click something that is not on the
screen.

## Orchestration and the worker

1. **Gateway** turns your request into a task, detects its language, and handles `stop` and Ctrl+C.
2. **Director** asks the planning model for a short list of sub-goals. Each sub-goal has one app, a
   "done when" condition you could check on the screen, and a few hints. Invalid plans are corrected once,
   and NELLY never falls back to a guessed plan. If the request is unclear, it asks you first.
3. **Plan check** (optional) asks the model whether the plan covers exactly what you asked for.
4. **Delegator** hands one sub-goal to a worker. It never plans and never judges.
5. **Worker** runs a small loop for that sub-goal: perceive, decide one action (`click`, `double_click`,
   `type`, `press`, `scroll`, `open_app`, `focus_window` or `finish`), pass it through safety, execute,
   and look again. It is limited to 8 actions per sub-goal, it looks again when the screen changed under it,
   and it brings the right window back when focus moved.
6. **Verify step** decides whether the sub-goal is finished, then moves to the next one, re-plans (at most
   twice), or asks you.
7. **Finalize** writes the report in your language: done, dry run, skipped, denied, failed or cancelled. It
   says "checked on the screen" only when a check on the screen confirmed every step.

## Safety and control

- **Dry run by default.** Nothing is clicked or typed unless `NELLY_LIVE_INPUT=1` is set.
- **One door to the machine.** Every action goes through the safety port, which answers `approved`,
  `needs_user_approval`, `rejected` or `blocked`.
- **You approve risky actions.** Deleting, sending, paying, submitting, installing and destructive keys always
  ask you. You can allow a whole task up front with `--allow-task` (or `allow:` in interactive mode), but that
  never covers those actions.
- **Stop at any moment.** Press Ctrl+C, type `stop`, or move the mouse into a screen corner.
- **Fails closed.** An unknown safety answer or a crashing safety module blocks the action.
- **What runs is what was approved.** Each approved action is hashed, and the hash is checked again just
  before the action runs.
- **Privacy.** Keys live only in `.env` or environment variables and are never printed. Screenshots are not
  sent to any model unless that is switched on. Saved state is redacted.

## Component status

| Component | Team | Status |
|---|---|---|
| Gateway (text input, session, stop) | 2 | Built · voice input planned |
| Director / planner | 2 | Built |
| Plan check (LLM) | 2 | Built, optional |
| Rule-based plan validation, plan approval in strict mode | 2 | Planned |
| Delegator | 2 | Built |
| Worker loop (perceive → decide → safety → execute) | 2 | Built |
| Action decider (LLM, on-screen ids only) | 2 | Built |
| Safety port | 2 | Built |
| Verify step | 2 | Partly: structural today; checking each "done when" condition from the last look is next |
| Escalate, finalize, report | 2 | Partly |
| Stop switch (Ctrl+C, `stop`, screen corner) | 2 | Built · hardware kill switch by Team 3 |
| Browser worker | 2 | Planned |
| Perception pipeline | 1 | Built (OCR + YOLO + fusion) · UIA layer planned · new UI detector in progress |
| Execution adapter | 1 | Partly: an interim executor stands in, Team 1's executor plugs in through a bridge |
| Safety policy / Dispatcher (`check()`) | 3 | Mock until delivered (`NELLY_SAFETY_MODULE`) |
| Database (checkpoints, audit log) | 3 | Partly: a local SQLite shim stands in until delivered |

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
`NELLY_DETECTOR_WEIGHTS` pointing at the detector weights. Without vision, NELLY uses a labelled fake screen,
and only in dry run. When you are ready for real input, set `NELLY_LIVE_INPUT=1`, start with harmless tasks,
and stay at the machine.

## Configuration

Everything is set with environment variables. The full list, with defaults, is in
[docs/ENVIRONMENT.md](docs/ENVIRONMENT.md). The ones you will use most:

| Variable | What it does |
|---|---|
| `NELLY_LLM_API_KEY`, `NELLY_LLM_BASE_URL`, `NELLY_LLM_MODEL` | The model provider and the fast model that decides each action. Keep them in `.env`. |
| `NELLY_PLAN_MODEL` | Optional stronger model, used only for planning (once per task). |
| `NELLY_LLM_MAX_TOKENS` | Upper limit on answer length. Raise it for reasoning models that otherwise cut their JSON. |
| `NELLY_LIVE_INPUT` | `1` = real mouse and keyboard. Unset = dry run. |
| `NELLY_CAPTURE` | `window` = read only the foreground window (much faster OCR). |
| `NELLY_DETECTOR_WEIGHTS` | Path to Team 1's detector weights. Without them vision falls back to weak proposals and NELLY refuses to act. |
| `NELLY_WARMUP` | Loads the vision models in the background while the planner thinks (on by default). |
| `NELLY_MAX_OBS_AGE` | How old (seconds) a look may be before a click on it is refused as stale. |
| `NELLY_TOP_ELEMENTS` | How many screen elements the model sees (10 to 200, default 60). |
| `NELLY_MAX_ACTIONS` | Actions allowed per sub-goal (default 8). |
| `NELLY_SAFETY_MODULE` | Module that provides Team 3's real `check(request)`. |

## Tools

| Command | What it answers |
|---|---|
| `python tools/time_breakdown.py` | Where does the time go, vision or model? (no clicks) |
| `python tools/vision_check.py --target "Save"` | Does the real vision find a target and give a click point? |
| `python tools/executor_check.py` | Does the executor move the mouse and type on this machine? (no vision) |
| `python tools/test_planning.py` | Does the planner break tasks down well? |
| `python tools/llm_bench.py --list` | Which models does my provider serve? |
| `python tools/llm_bench.py --models a,b` | Which model should decide actions and which should plan? (synthetic screens) |
| `python tools/run_viewer.py runs/run_X.json` | Turn a run trace into one HTML page |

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
| `graph/` | LangGraph wiring, state, nodes (director, plan check, delegate, verify, escalate), the worker loop, the action decider and the safety port |
| `vision/` | The only door to Team 1's perception: adapter, relevance ranking, quality gate, target checks, warm-up |
| `execution/` | Interim desktop executor (dry run by default) and the bridge to Team 1's executor |
| `persistence/` | Checkpoints and audit log with secrets redacted; local SQLite shim until Team 3's store arrives |
| `verifier.py` | Per-step verification |
| `schemas/`, `specs/` | Shared contracts with Team 1 and Team 3 |
| `tools/`, `tests/` | Diagnostics and offline tests |
| `docs/` | Environment variable reference |

## Teams

| Team | Owns |
|---|---|
| Team 1 | Perception (capture, OCR, UI detection, fusion, grounding) and execution |
| Team 2 | Orchestrator and brain: planning, delegation, worker loop, safety port, verification, reporting (this repository) |
| Team 3 | Safety policy and Dispatcher, database (checkpoints, audit log) |

## Roadmap

- **Speed:** Windows UI Automation first with vision as fallback; OCR on GPU or a lighter OCR; skip a look
  when the screen has not changed.
- **Detection:** finish integrating the new UI detector and compare it with the old one on the same screens.
- **Verification:** confirm each sub-goal's "done when" condition from the last look, with evidence.
- **Models:** a fast model for each action and a stronger one for planning, chosen with `tools/llm_bench.py`.
- **Integration:** Team 3's real safety module and database; Team 1's executor as the default.
- **Reach:** voice input, a browser worker, and more applications.

## Contributing

- Work on a branch and open a pull request. Nothing is pushed straight to `main`.
- Never commit `.env`, keys, screenshots, OCR text, traces (`runs/`), logs or `agent.db`.
- Keep honesty labels. A dry run is never a success.
- Use team names, not personal names, in code, commits, docs and diagrams.
