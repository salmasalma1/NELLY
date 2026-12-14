# Environment variables

Every setting the delegator reads, in one place. All of them are optional; the default is in brackets.
Secrets (API keys) belong in `.env`, which is never committed. Never paste their values into logs or issues.

## Safety: real input and approvals

| Variable | Meaning |
|---|---|
| `NELLY_LIVE_INPUT` | `1` = real mouse and keyboard. [unset = **dry run**: nothing is clicked or typed] |
| `NELLY_DRY_RUN` | `1` = force a dry run, even if `NELLY_LIVE_INPUT=1` (tests set it). |
| `NELLY_POLICY_MODE` | `standard` (ask only for the always-ask list) or `strict` (also ask for anything above low risk). [standard] |
| `NELLY_APP_ALLOWLIST` | Comma list of apps that need no approval. [the Safety schema's apps] |
| `NELLY_SAFETY_MODULE` | Importable module with callable `check(request)`: the real safety module. Live mode fails closed if Mock is resolved, except for the explicit restricted development profile described below. |
| `NELLY_ALLOW_MOCK_LIVE` | Process-scoped explicit opt-in used only with `NELLY_MOCK_LIVE_PROFILE=restricted_mock_live`; the launcher asks for both `ALLOW RESTRICTED MOCK LIVE` and `RUN-LIVE`. Never persist these values in `.env`. |
| `NELLY_MOCK_LIVE_PROFILE` | Must equal `restricted_mock_live` together with the opt-in above. Mock remains reported as Mock and `live_safe=false`; actions are limited to one verified Notepad session and its owned dialogs. |
| `NELLY_EXECUTOR` | `desktop` (old name `team1` still accepted) = run the desktop executor through `execution/executor_bridge.py`. [our interim executor] |

`NELLY_PLAN_CHECK=off` skips only the model plan-review step. It does not select Live Input, change the Safety provider, or enable Mock Live compatibility. Default launcher mode is DRY RUN. To use the restricted Mock development mode, run `Start-NELLY.ps1 -LiveInput -AllowMockLive` and enter both exact confirmations in the launcher. The CLI equivalent is `python run.py --allow-mock-live [--trace]` and asks the same confirmations. Without those explicit opt-ins, Mock remains blocked for Live Input.

## Vision (nelly_vision)

| Variable | Meaning |
|---|---|
| `NELLY_DETECTOR_WEIGHTS` | Weights of the LEGACY detector, used only with `NELLY_DETECTOR_BACKEND=yolo`. The default detector reads `NELLY_OMNIPARSER_V3_WEIGHTS` instead. |
| `NELLY_VISION` | `off` / `0` / `fake` = do not use the vision package (labelled fake screen, dry runs only). |
| `NELLY_ALLOW_FAKE_VISION` | `1` = allow the fake screen even with live input (not recommended). |
| `NELLY_VISION_TIMEOUT` | Seconds one vision call may take before the step stops as needs_review. `0` = no limit. [180] |
| `NELLY_CAPTURE` | `window` = vision reads only the foreground window (the vision package's capture_window), which makes OCR much faster; anything else = the whole screen. [screen] |
| `NELLY_WARMUP` | `0` = do not load the vision models in the background when a task starts. By default they load from a blank picture while the planner thinks, so the first real look is not the slow one. It never reads the screen. [on] |
| `NELLY_OCR_BACKEND` | `inprocess` (or unset) = PaddleOCR inside the agent process; `process` = the isolated OCR worker (started on the first read, kept alive, closed at exit; needs the vision package's `nelly_vision.ocr_process`). The vision package's own default is `process`. Use the vision package's names: their Perceiver reads this variable too and refuses `inline`. [unset = in-process] |
| `NELLY_OCR_DEVICE` | Device of the OCR worker (`process` backend only). The OCR worker currently needs CUDA Paddle. [cuda] |
| `NELLY_OCR_PYTHON` | Python interpreter that runs the OCR worker, e.g. the vision package's `.venv_ocr`. [the agent's own] |
| `NELLY_OCR_MODEL_CACHE` | Folder with the locally staged OCR models for the worker (runs never download them). [the vision package's default] |
| `NELLY_OCR_STARTUP_TIMEOUT`, `NELLY_OCR_REQUEST_TIMEOUT`, `NELLY_OCR_SHUTDOWN_TIMEOUT` | Seconds for the worker to start, to answer one read, and to stop. Invalid values use the default. [120, 60, 5] |
| `NELLY_TOP_ELEMENTS` | How many screen elements the model sees, most relevant to the goal first (10 to 200). More = more tokens and time per decision. [60] |
| `NELLY_MIN_FREE_MEM_GB` | Free memory (RAM + page file) below which OCR is never started (it crashed the process when memory was low). [3] |
| `NELLY_MAX_OBS_AGE` | Maximum age in seconds of an observation used for a click (our resolver and, through the bridge, the desktop executor). [15] On a CPU one look takes longer than 15 s, so `.env.example` sets 120; window moves and resizes are still checked before each click. |
| `NELLY_OCR_LANGS`, `NELLY_DETECTOR_IMGSZ` | Read by the vision package itself (OCR languages, detector input size). |
| `NELLY_PARALLEL_VISION` | `0` / `off` = run the detector, then OCR, one after the other. Otherwise OCR runs on its own long-lived thread while the detector runs (a look took 30.1 s one after the other on a 6-core CPU). Unset = on for a CPU detector, off for a CUDA detector: on one GPU the two models slow each other down (GTX 1050 Ti: detect 0.25 s -> 0.85 s, #105). Set `1` to force it on. [on for CPU, off for CUDA] |
| `NELLY_TORCH_THREADS` | CPU threads for the detector. Set again before every detection, because loading PaddleOCR in the same process lowers PyTorch to 1 thread (detector 6 s -> 13 s). [physical cores: logical CPUs / 2] |
| `NELLY_LAYOUT_FREE_KEYS` | `0` / `off` = type and press keys with pyautogui as before. Otherwise the interim executor types Unicode characters and sends shortcuts as fixed key codes (`execution/win_input.py`), so typing works in any keyboard layout. With an Arabic layout, pyautogui typed only the spaces and Ctrl+V / Ctrl+K never arrived. [on] |
| `NELLY_DETECTOR_BACKEND` | Detector of the vision package: `omniparser_v3` (YOLOv9 TorchScript, CPU), `yolo` (legacy Ultralytics detector, needs `ultralytics`), `edge` (classical edge proposals, needs opencv) or `none`. [omniparser_v3] |
| `NELLY_OMNIPARSER_V3_WEIGHTS` | Path to the `omniparser_v3` detector weights. Weights are never in git or installed by pip. [`models/omniparser_v3/best.pt` in the repository root; `models/` is git-ignored] |
| `NELLY_MODELS_DIR` | Model cache folder defined by the vision package (not used by the default code paths). [`~/.cache/nelly`] |
| `NELLY_UIA_ENABLED` | `0` = do not read Windows UI Automation controls (read-only; it never invokes controls or reads password values). [1] |
| `NELLY_UIA_FAST_PATH` | `0` = do not ground a target directly from a confident UI Automation match. [1] |
| `NELLY_UIA_MAX_NODES`, `NELLY_UIA_MAX_DEPTH`, `NELLY_UIA_TIMEOUT` | Limits of one UI Automation walk: controls read, tree depth, seconds. [450, 9, 2.0] |
| `NELLY_ALLOW_REMOTE_VLM` | `1` = allow the vision package to send a screenshot to a remote VLM. Off by default, and screens with password fields are always refused. Our adapter also calls vision with `allow_vlm=False`. [0] |
| `NELLY_QWEN_BASE_URL`, `NELLY_QWEN_MODEL`, `NELLY_QWEN_TIMEOUT` | VLM fallback endpoint (OpenAI-compatible; a `localhost` URL counts as local), model name and timeout in seconds. The key is read from `GROQ_API_KEY`. [`https://api.groq.com/openai/v1`, `qwen/qwen3.8-27b`, 30] |

## Worker

| Variable | Meaning |
|---|---|
| `NELLY_MAX_ACTIONS` | Actions the worker may take per sub-goal. [8] |
| `NELLY_REGROUND_RETRIES` | Fresh looks after a "the screen changed" refusal (stale, window_*, wrong_window) before escalating. [2] |
| `NELLY_FIND_RETRIES` | Extra looks when the model finds no usable target on screen; each failure is fed back so it tries another way. 0 = stop at once, max 10. [3] |
| `NELLY_ACTION_DECIDER` | `legacy` = force the no-model prefix parser. |
| `NELLY_VERIFIER` | `screen` (or unset) = verify each sub-goal from the worker's last look, text only, no picture sent: the flag's quoted text, file names, paths and numbers must appear on that screen, otherwise one short text-only model call decides; `vlm` = send the screenshot to a vision model (slow); `rule` = structural check only. [screen] |

## Interim executor (`execution/desktop_adapter.py`)

| Variable | Meaning |
|---|---|
| `NELLY_ACTION_PAUSE` | Pause between pyautogui actions, seconds. [0.4] |
| `NELLY_SETTLE` | Wait before the after-action screenshot, seconds. [0.6] |
| `NELLY_OPEN_WAIT` | Wait after open_app, seconds. [2.5] |
| `NELLY_SHOTS_DIR` | Folder for after-action screenshots. [system temp folder] |

## Model (LLM)

| Variable | Meaning |
|---|---|
| `NELLY_LLM_API_KEY`, `NELLY_LLM_BASE_URL`, `NELLY_LLM_MODEL` | Any OpenAI-compatible provider; the single source for every model call. When any of them is set, the DashScope variables are ignored. Set the model together with the base URL. Key in `.env` only. |
| `NELLY_LLM_TIMEOUT` | Seconds to wait for the model's answer before the call fails with a clear error. [60] |
| `NELLY_LLM_RETRIES` | How many times a failed model call is retried (503, timeout, dropped connection) before it fails. 0 to 8. [2] |
| `NELLY_LLM_MAX_TOKENS` | Optional upper bound on the length of one model answer (a cut-off answer is re-asked once). Unset = the provider default. [unset] |
| `NELLY_PLAN_MODEL` | Optional: a different (stronger) model used ONLY for planning; it wins over NELLY_LLM_MODEL for that call. Unset = the normal model. [unset] |
| `NELLY_LLM_REASONING_EFFORT` | Reasoning effort for the per-action decider: `none`, `minimal`, `low`, `medium` or `high`. Reasoning models answer much faster with `minimal` / `low`. A provider that refuses the setting is asked again without it. [provider default] |
| `NELLY_PLAN_REASONING_EFFORT` | Reasoning effort for planning only (same values); never inherits the decider's setting. [provider default] |
| `NELLY_PLAN_CHECK` | `off` = skip the model's review of the plan: the planner writes it and the run goes straight on, UNCHECKED (shown as method "skipped", reason disabled_by_NELLY_PLAN_CHECK). [on] |
| `DASHSCOPE_API_KEY`, `DASHSCOPE_BASE_URL` | **Legacy** provider settings, used only when no `NELLY_LLM_*` variable is set. Key in `.env` only. |

## Store, persistence and output

Voice and greeting settings are documented in [VOICE_IO.md](VOICE_IO.md): `NELLY_GREETING_ENABLED`, `NELLY_GREETING_TEXT`, `NELLY_GREETING_SPEAK`, `NELLY_GREETING_VOICE_ID`, ASR and TTS configuration, `NELLY_WEB_MAX_SESSIONS`, and `NELLY_WEB_ORIGINS`. Provider 429s are reported separately from user clarification; a retry is offered only when no desktop actions were dispatched.

| Variable | Meaning |
|---|---|
| `NELLY_PERSIST` | `0` = turn persistence off. |
| `NELLY_DB` | The store's database file. [agent.db] |
| `NELLY_DB_BACKEND` | Force a store backend. |
| `NELLY_CHECKPOINT_MODULE` | Which store module to import. |
| `NELLY_REQUIRE_STORE` | `1` = fail instead of using the built-in shim. |
| `NELLY_STORE_PATH`, `NELLY_STORE_PATH_CAPABLE` | Where the team store lives, and whether it accepts a path. |
| `NELLY_GRAPH_DB` | LangGraph checkpoint file (separate from the store). |
| `NELLY_QUIET` | `1` = `run.py` prints no progress. |
| `NELLY_TRACE` | `1` = same as `python run.py --trace`: write `runs/run_<id>.json` and `.html` (the run viewer page). |
| `NELLY_TRACE_DIR` | Folder for the trace files. [runs] |
| `NELLY_TRACE_FULL` | `1` keeps window titles and screen text in the trace. Default: hidden. Such a file is private; clean it before showing it. |
| `NELLY_TEST_CAPTURE_DIR` | Folder (outside the repository; a path inside it is refused) where every look of a test session is kept: screenshot, boxed screenshot, full observation, and a summary with the vision time per part, element counts per source and the decision. Off when unset. The files are private. |

## Start-up checks

`run.py` prints a `[startup] WARNING` line when the weights variable of the detector that will run (`NELLY_OMNIPARSER_V3_WEIGHTS` by default, `NELLY_DETECTOR_WEIGHTS` with `NELLY_DETECTOR_BACKEND=yolo`) is not set or points to a missing file, and when free memory is below `NELLY_MIN_FREE_MEM_GB`. The checks only read; they never start a model and never print a secret.
# Restricted Mock Live Notepad profile

`Start-NELLY.ps1 -LiveInput -AllowMockLive` is a local development compatibility profile, not a real Safety provider. It requires the launcher's exact `ALLOW RESTRICTED MOCK LIVE` and `RUN-LIVE` confirmations. The launcher sets process-scoped `NELLY_ALLOW_MOCK_LIVE=1`, `NELLY_MOCK_LIVE_PROFILE=restricted_mock_live`, and `NELLY_EXECUTOR=desktop`; it restores their prior values when Uvicorn exits. The matching CLI entry point is `python run.py --allow-mock-live` and uses the same confirmations and executor.

The profile scopes input to the single verified Notepad HWND opened/focused for the current session and to dialogs whose live Win32 root owner is that exact HWND. File selection is limited to absolute local `.txt` paths beneath the current user's profile, entered through a verified UI Automation filename control. UNC/device paths, protected directories, shell execution, other apps, deletion controls, and unverified dialogs remain blocked. Changes to an already-open document and overwrite confirmation require the bound Safety approver; a headless run without one pauses. If the installed Notepad dialog does not expose the filename control identity, the action fails closed.

`NELLY_PLAN_CHECK=off` only affects plan validation; it does not enable live input or change Safety decisions.
