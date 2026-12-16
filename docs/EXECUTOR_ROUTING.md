# How NELLY chooses its executor

NELLY chooses by itself. The user describes the task and never names an executor, and is never asked to pick one.

| The step is about | Runs on |
|---|---|
| a web site: open, search, read, find information, fill in | Playwright, in NELLY's own browser |
| a tab, page or login the user already has open ("this page", "the Gmail tab I have open", "التاب اللي فاتحها") | Desktop Executor |
| a browser the user names ("in Chrome", "افتح كروم") | Desktop Executor |
| browser menus, extensions, bookmarks, saving files | Desktop Executor |
| a Windows application | Desktop Executor |

One-time setup: Playwright is installed and `NELLY_PLAYWRIGHT=1`. Until then everything runs on the Desktop Executor.

## Who decides

1. The **planner** (the model) labels each step `browser` or `native`. This is only a proposal.
2. **Code** decides right before the step starts (`execution/routing_policy.py`), from the user's own words and the step:
   - the user's own browser or open tab always goes to the Desktop Executor, whatever the label says
   - ordinary web work goes to Playwright, even if the planner named Chrome
   - in a mixed request each step is matched with its part of the request; if that is not clear, the user's own browser wins
3. The **router** sends every action to that executor only.

A corrected label is printed (`[route] ...`) and kept in the run trace (`backend`, `backend_reason`).

## Three separate permissions

| Question | Rule | Asked |
|---|---|---|
| Which executor? | routing policy | never |
| May NELLY open and read this site? | `NELLY_BROWSER_SITES`, or the user's answer | listed sites: never; others: once per task, or once per session |
| May NELLY send, buy, delete, submit or change data? | safety gate | every time, on every site |

On an allowed site, opening pages, following links, searching and reading need no question. A link is asked about only
when its short label or its address does something ("Delete account", `/logout`).

## What it finds

When a step looks something up, the answer is shown in the report under "What I found", with the site, and passed to the
later steps as data. Every number in it must be on the page, or the answer is refused. It is not written to the store.

## Limits it never crosses

- **Logins:** NELLY never types, reads or stores a password. It stops and tells the user to log in with
  `python tools/browser_login.py https://site`. That login lives in NELLY's own browser profile.
- **No silent change of executor:** a step that fails, is refused or needs a login stays with its executor, also after a
  re-plan. The user is told what happened.
- **Several browsers open:** if the user says "this page" and more than one browser has a window open, NELLY asks which
  page is meant.

## Known limit

Recognising "my open tab" is done with English and Arabic wording rules, so an unusual phrase can be missed. Then the
planner's own note ("the user's open tab") is the second check. If both miss it, the step opens in NELLY's browser, where
the site and action rules still apply. Add the phrase to `tests/test_routing_policy.py` and to the rules.
