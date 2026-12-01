# Working on NELLY

## One branch per module

Every module has its own long-lived branch. Work for a module goes to that branch, and the branch is merged into
`main` through a pull request. Nobody pushes to `main` directly.

| Branch | Module | Folders and files |
|---|---|---|
| `module/vision` | Perception: capture, UI Automation, detector, OCR, fusion, grounding | `nelly_vision/`, `vision/`, `contracts/` (shared with execution) |
| `module/execution` | Desktop executors and the executor bridge | `execution/` |
| `module/orchestrator` | LangGraph flow, worker loop, action decider, verification | `graph/` (except `graph/safety_port.py`), `verifier.py` |
| `module/planning` | Planner, prompts, model provider, shortcut knowledge | `reasoning.py`, `planner.py`, `llm.py`, `knowledge/`, `tools/llm_bench.py`, `tools/test_planning.py` |
| `module/safety` | Safety gate and its schemas | `graph/safety_port.py`, `schemas/safety/` |
| `module/database` | Checkpoints and audit log | `persistence/`, `specs/db-integration/` |
| `module/gateway` | Input, session, report, run traces, entry point | `gateway/`, `run.py`, `tools/run_viewer.*` |

Shared files (`tests/`, `docs/`, `README.md`, `requirements*.txt`, other `schemas/` and `tools/`) can change on any
module branch. Keep those changes small and say why in the pull request.

## Daily flow

1. Start from the module branch, up to date with `main`:
   ```bash
   git fetch origin
   git checkout module/<name>
   git merge origin/main          # bring in what other modules merged; never rebase or force-push a module branch
   ```
2. Commit only files of your module (plus the shared files you need). A change that touches two modules is split
   into one commit and one pull request per module.
3. Run the offline tests before pushing:
   ```bash
   python tests/run_all.py
   python tests/run_without_vision.py
   ```
4. Push the module branch and open a pull request `module/<name>` -> `main`:
   ```bash
   git push origin module/<name>
   ```
5. After a pull request is merged, merge `main` back into every module branch you work on (step 1), so the
   branches do not drift apart. Merge small and often: a module branch that waits weeks is hard to merge.

For a larger piece of work you may branch from the module branch (`module/<name>-<topic>`) and open the pull
request into `module/<name>`.

## Rules

- Dry run is the default. Real mouse and keyboard input only with `NELLY_LIVE_INPUT=1`, with a person at the machine.
- Never commit `.env`, keys, screenshots, OCR text, run traces (`runs/`), logs, `agent.db` or model weights.
- Keep honesty labels (`dry_run`, `mock`, `skipped`, `interim`, `fake`). A dry run is never a success.
- Name parts by what they do (the vision package, the desktop executor, the orchestrator, the safety module, the
  storage module), not by team or person.
- The person who wrote the code is the commit author; when someone else commits it for them, use
  `git commit --author="<name> <github noreply email>"`. Co-authors go in `Co-authored-by:` lines.
- No force push, no history rewrite on shared branches.
