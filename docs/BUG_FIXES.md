# The 8 bug fixes from the first review

16 December 2026. All 8 bugs are fixed and merged into `main` through
[PR #193](https://github.com/salmasalma1/NELLY/pull/193). Three could let NELLY act without permission, four gave a
wrong result or a crash, and one saved private screen text. Each bug was reproduced before it was fixed, and each fix
has a test.

## Safety

| # | Problem | Now | Main file |
|---|---|---|---|
| 1 | Clicks on "Buy now", "Pay", "Place order", "Uninstall", "حذف" and "Send." ran without approval. | They ask every time. | `graph/safety_port.py` |
| 2 | After the user refused an action, NELLY planned again and asked 3 times in total. | It stops after the first "no" and reports "denied". | `graph/nodes/verify.py` |
| 3 | If a task started with `allow:` paused with a question and the user typed `stop`, the next task kept the permission. | `stop` ends the permission too. | `gateway/session.py` |

## Wrong results and crashes

| # | Problem | Now | Main file |
|---|---|---|---|
| 4 | For a goal like "notes.txt is no longer there", seeing notes.txt on screen counted as proof that it was deleted. | NELLY recognises "is gone" goals, so seeing the name no longer counts as proof. | `verifier.py` |
| 5 | A model answer of "false" written as text was read as true. | Only a real true counts as a pass. | `verifier.py`, `graph/nodes/plan_check.py` |
| 6 | A full plan of 8 sub-goals plus a re-plan could pass LangGraph's limit of 25 steps and crash halfway. | The limit is 100. With the default settings a run needs at most 58. | `graph/builder.py` |
| 7 | Two sub-goals with the same name made a finished task show as "incomplete". | Each sub-goal is counted by its position and name. | `graph/node_status.py` |

## Privacy

| # | Problem | Now | Main file |
|---|---|---|---|
| 8 | The full list of on-screen text (`all_elements`) was saved to `agent.db` unmasked. | Its text is masked before saving. | `persistence/redact.py` |

## Tests

The offline suite gave 70 passed and 1 failed on Linux. The failure, `test_win_input.py`, checks Windows-only key sizes
and failed before the fixes too. Run everything with `python tests/run_all.py`.

| Test | Covers fixes |
|---|---|
| `tests/test_safety_pay_and_labels.py` | 1, 2 |
| `tests/test_verify_honesty.py` | 2, 4, 5, 7 |
| `tests/test_long_run.py` | 6 |
| `tests/test_session_permission_and_denied.py` | 2, 3, 7 |
| `tests/test_redact_all_elements.py` | 8 |

The same pull request also repaired `test_keyboard_focus.py`, which passed only when Discord was open on the PC.

## Still open

- **Not tested live:** the fixes have not been tried on a real Windows screen or with a real model.
- **`Voice-Agent` conflicts** with `main` in two files:
  - `graph/builder.py`: keep the branch's routing and the new step limit.
  - `graph/nodes/verify.py`: keep the branch's failure handling, with the "user said no" check placed before it.
