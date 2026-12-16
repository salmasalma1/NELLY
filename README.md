## The system at a glance

built by three teams around one loop: **Plan → Delegate → Perceive → Act → Verify → Report.**

```
TaskRequest -> Director (plan) -> Plan check -> Delegate -> Worker -> Verify step -> next | replan | escalate -> Finalize

Worker (one per sub-goal):  Perceive -> Decide ONE action -> Safety port -> Execute -> Perceive again
```

## Perception: how NELLY understands the screen

NELLY uses a **hybrid adaptive perception pipeline**: it tries the fastest reliable source first and falls
back to heavier ones only when needed. Whatever the source, the result is one structured description of the
screen, so the planner and the worker never care where it came from.

```
Screen capture -> UI Automation (found and confident?) --yes--> Structured screen
                        | no
                        v
                 OCR + UI detector (YOLO) -> Fusion and grounding (confident?) --yes--> Structured screen
                                                     | no
                                                     v
                                               VLM fallback -> Structured screen

Structured screen -> Planner / worker -> Safety -> Executor -> Post-action verification
```

| Stage | What it does | Status |
|---|---|---|
| Screen capture | Whole screen, or only the foreground window (`NELLY_CAPTURE=window`, much faster OCR) | Built |
| Windows UI Automation | Reads control names, roles and positions straight from Windows, in milliseconds | Planned (needs agreement on the vision side; not measured yet) |
| OCR | Reads the text on the screen (PaddleOCR) | Built (slow on CPU: 12 to 30 s per look) |
| Object detection | Finds icons and controls with a custom YOLO model trained on UI | Built; a new UI detector is being integrated and compared with the old one |
| Fusion and grounding | Merges text and boxes into elements, finds the target, gives the click point (the vision package's coordinate manager) | Built |
| Quality gate | Rejects stale, unclear or low-quality looks before anything is clicked | Built |
| VLM fallback | A vision-language model handles ambiguous screens | In the vision package's interface, off by default so screenshots stay on the machine |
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


## Quick start (try NELLY on your own PC)

You need: Windows 10 or 11, Python 3.11 to 3.13 (torch 2.15 needs 3.11; PaddleOCR has no 3.14 build), about 8 GB of free RAM, an API key
for any OpenAI-compatible model provider, and the detector weights file `best.pt` (not in git: ask the team).

**1. Get the code and install**

```powershell
git clone https://github.com/salmasalma1/NELLY.
cd NELLY.
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt             # includes screen reading on the CPU (requirements-vision.txt, large)
```

An NVIDIA card makes screen reading much faster, but needs other builds: see [docs/VISION_GPU.md](docs/VISION_GPU.md)
(a GTX 10xx needs its own file).

**2. Settings**

```powershell
copy .env.example .env
notepad .env
```

Fill in `NELLY_LLM_API_KEY`, `NELLY_LLM_BASE_URL` and `NELLY_LLM_MODEL`. Put `best.pt` at
`models\omniparser_v3\best.pt` inside the clone (create the folders; git ignores them) and no path is needed;
if you keep it somewhere else, uncomment `NELLY_OMNIPARSER_V3_WEIGHTS` and set the real path. `.env` is git-ignored: never commit it or paste the key anywhere.

For Arabic in PowerShell, run once per window: `chcp 65001` and `$env:PYTHONUTF8 = "1"`.

**3. Dry run first (nothing is clicked or typed)**

```powershell
python run.py --trace "open Notepad and type hello"
```

The first run downloads the OCR models and takes a few minutes. Check the start-up lines: no warning about the
detector weights, and the model name you set. The trace and an HTML viewer go to `runs\`.

**4. Real input, only when you are at the machine**

```powershell
$env:NELLY_LIVE_INPUT = "1"
python run.py --trace
```

Then type a task. Start with harmless ones (Notepad, Calculator). Sending, deleting, buying and similar always ask
`y/n` first. To stop: type `stop`, press Ctrl+C, or move the mouse into a screen corner. Minimize other AI agent
windows and keep your hands off the mouse and keyboard while it works.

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
| `NELLY_OMNIPARSER_V3_WEIGHTS` | Path to the detector weights (YOLOv9, not in git). Without them vision falls back to weak proposals and NELLY refuses to act. `NELLY_DETECTOR_WEIGHTS` is only for the legacy detector (`NELLY_DETECTOR_BACKEND=yolo`). |
| `NELLY_WARMUP` | Loads the vision models in the background while the planner thinks (on by default). |
| `NELLY_MAX_OBS_AGE` | How old (seconds) a look may be before a click on it is refused as stale. |
| `NELLY_TOP_ELEMENTS` | How many screen elements the model sees (10 to 200, default 60). |
| `NELLY_MAX_ACTIONS` | Actions allowed per sub-goal (default 8). |
| `NELLY_SAFETY_MODULE` | Module that provides the real `check(request)`. |

## Two ways to act

| Backend | Used for | How |
|---|---|---|
| Desktop executor (default) | Windows apps, and any browser window you already have open | mouse, keyboard, screen |
| Playwright (off unless `NELLY_PLAYWRIGHT=1`) | web pages in NELLY's own, separate browser | the page itself, no coordinates |

NELLY chooses by itself, with a rule in code: web sites go to its own browser, and Windows apps and the browser tabs you
have open go to the desktop executor. You never pick one ([docs/EXECUTOR_ROUTING.md](docs/EXECUTOR_ROUTING.md)).
A refused or failed action never moves to the other backend by itself. Sub-goals run one after the other. Opening a
site and acting on it are separate permissions, and NELLY never types passwords. Settings: the Browser section of
[docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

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
python tests/run_without_vision.py    # the same checks on a machine without the vision package
```

Every test fakes the model and drives the real nodes and routing. A test that cannot run on a machine
(for example, when the vision package is missing) reports `SKIP` and does not count as a failure.

