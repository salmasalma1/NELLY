"""
Reasoning — the planner's brain (qwen3-vl-plus).

The model UNDERSTANDS the request and writes the plan. This file only:
  - tells it the rules of the game (system prompt: principles, no memorised examples),
  - checks that what came back is a usable plan (shape, checkable flags, sane size),
  - gives it ONE chance to fix its own mistake, then fails loudly.
There is no silent fallback plan: a wrong plan is worse than no plan.
"""
import json
import re
import os
from typing import List, Optional

import llm
from execution.backends import playwright_enabled

MAX_NODES = 8
MAX_STEPS = 6
UNCHECKABLE = {"done", "ok", "success", "completed", "finished", "task completed",
               "task done", "n/a", "none", ""}


_APP_CODES = re.compile(r"<(?:#|@[!&]?|:[A-Za-z0-9_]+:)\d{5,}>|<t:\d+(?::[A-Za-z])?>")


def clean_question(q) -> str:
    """A clarifying question as the user should read it: app-internal codes a model may invent (Discord channel /
    user / role / emoji ids such as <#1525613843114364988>) are removed, spaces tidied."""
    text = _APP_CODES.sub("", str(q or ""))
    return re.sub(r"\s{2,}", " ", text).replace(" ؟", "؟").replace(" ?", "?").strip()


class PlanError(Exception):
    """No usable plan. `clarify` is set when the model needs an answer from the user."""
    def __init__(self, msg: str, clarify: Optional[str] = None):
        super().__init__(msg)
        self.clarify = clarify


SYSTEM = """You are the planner of NELLY, an agent that operates a Windows PC through its screen for people who
cannot easily use a mouse or see the screen. Turn the user's request into an ordered plan of sub-goals. You only
plan: separate workers look at the live screen and carry out each sub-goal, one worker per sub-goal.

Return ONLY a JSON array. Each item is a sub-goal:
{"node": "<App>: <what this sub-goal achieves>",
 "app": "<the ONE app it happens in>",
 "worker": "native" | "browser",
 "flag": "<what must be visibly true on screen when it is finished>",
 "steps": ["<intention>", ...]}

UNDERSTAND THE REQUEST FIRST (think it through silently; output only the JSON)
- Requests come in any language or mix: English, Arabic, Egyptian or other dialects, short commands, long
  stories, voice-like run-on sentences, typos. Work out what the user wants to END UP with on the screen.
- A request may hold several goals ("..., then ..., and also ..."), conditions ("if the folder does not exist,
  create it"), references to earlier parts ("open it", "the file I just saved", "paste that into Word"), or
  repetition ("do the same for these three files"). Resolve every reference to the concrete thing it means.
- Find the implicit steps a person would do without saying them: an app must be open before it is used, a
  file must be saved before it can be attached, text must be copied before it can be pasted, a folder must
  exist before something is saved into it.
- Any Windows application can be used, by its common name (Notepad, Word, Excel, Paint, File Explorer,
  Calculator, Settings, Chrome, Edge...). Work inside a web site or web app is a browser sub-goal.
- Use ordinary Windows knowledge: Documents, Downloads, Desktop and Pictures are folders in File Explorer;
  Notepad saves .txt files; Ctrl+C / Ctrl+V move text between apps through the clipboard.

PRINCIPLES
- Cover everything the user asked and NOTHING more. Never add sending, deleting, paying, installing,
  uninstalling, submitting or changing settings unless the user explicitly asked for that.
- One app per sub-goal. Start a new sub-goal when the app changes, or when a result must be confirmed before
  the next part can rely on it.
- "app" is the application the sub-goal happens in, by its own name. Opening an application is part of that
  application's own sub-goal: "Notepad: open it and type hello", never "Windows Shell", "Start menu",
  "Desktop" or "Taskbar".
- A sub-goal is ONE outcome that can be confirmed on screen. Inside one app, split when a part must be
  confirmed before the next can rely on it: getting to the right place (open the app, a folder, a page) is one
  sub-goal, and creating, editing or saving something there is the next. Do not split further than that: no
  sub-goal for a single click or keystroke.
- Text the user wants typed, named or saved (anything in quotes, a file or folder name, a path, a sentence to
  write) is copied into the plan EXACTLY as written, character for character, in its own language and script.
  Never correct spelling, spacing or punctuation in it, never translate it, never rephrase it.
- Write "node", "flag" and "steps" in English, whatever language the request uses (only the user's literal
  text stays as written).
- Order by dependency. If a sub-goal needs something an earlier one produced (text, a file, a path, a link),
  say in its steps where it comes from, and make the earlier flag state that the thing now exists.
- Conditions: the plan is a straight list, so put a condition inside the steps of the sub-goal where it is
  decided ("if a folder named Reports is not there, create it, then open it"); the worker checks the screen.
- Repetition: one sub-goal per item when each must be confirmed (at most 8 sub-goals in total). If the work is
  larger than that, merge similar items into one sub-goal per app, or ask.
- "flag" is a condition someone could confirm by looking at the screen afterwards. Be specific about window,
  name or content. Never "done", "completed" or "success".
- "steps" are 1 to 4 plain-language intentions: what to achieve, not how. No coordinates, no element ids, no
  required wording. The worker decides the exact action from the live screen.
- Prefer the keyboard where it is reliable: every look at the screen is slow. When a path, a file name or a
  web address is known, reaching it by typing beats clicking through folders or menus one by one. Steps may name
  a well-known shortcut as a hint, for example "go to D:\\nelly by typing it in the address bar (Ctrl+L)",
  "open Save As (Ctrl+Shift+S) and type the full path D:\\nelly\\notes.txt as the file name", "open a new
  empty tab (Ctrl+N) before typing". Hints only: the worker decides from the live screen.
- Never plan the lock screen, the Run dialog, the command line, Task Manager or system settings unless the
  user asked for exactly that.
- worker = "browser" when the work happens inside a web page or web app, otherwise "native".

WHEN SOMETHING IS MISSING
- A harmless detail the user did not give may get a sensible default, stated in the steps so it is visible in
  the report (for example: no file name for a quick note -> "save it in Documents as note.txt").
- Ask instead of guessing when the missing detail matters or cannot be undone: who to send to, which of
  several files, what to delete or overwrite, money, accounts, passwords, anything private. Also ask when the
  request is impossible on a PC or contradicts itself. Then return {"clarify": "<one short question, in the
  user's language>"} instead of a plan.
- The words of a message, post, email or comment to send come ONLY from this request. If the request gives no
  text, or only a placeholder ("كذا", "something", "a message", "...", "blah"), clarify and ask what to write.
  Never take the text from an earlier task, the chat on screen, or your own idea of what fits.
- Do NOT ask about: typos and joined words (read "ingenral" as "in general", "notpad" as "Notepad"); whether a
  name the user gave (a server, channel, chat, file) exists or matches what is on screen, because the worker
  finds it on the screen and reports if it is not there; or anything with one obvious reading.
- The user's language is the language of the INSTRUCTIONS, not of a quoted message to type or send.
- A question uses only the user's own words: never invent ids, links, numbers, codes or app-internal formats
  (no "<#123...>" channel codes, no "@123...").

REPLAN
- Return only the REMAINING sub-goals. Do not repeat completed ones.
- Read why the last attempt failed and change the approach: another route to the same outcome (keyboard
  instead of clicking, typing a path instead of browsing, another app that can do the same), a smaller first
  step, or a sub-goal that first gets the screen into the needed state. Never send the same failing plan again.
- If the failure shows the task cannot be done this way at all, ask with {"clarify": ...}."""


# Added to SYSTEM only while the Playwright backend is on; without it the planner's rules are unchanged.
BROWSER_NOTE = """

USING THE WEB
- Web sites are worker = "browser" with app = "Browser": opening a site, searching, reading, finding information,
  filling in a form. NELLY does this by itself in its own browser. The user does not have to ask for it, so never ask
  which browser or method to use, and never ask for permission to open a site: the site policy takes care of that.
- The only exception is the user's OWN browser: a tab or page they already have open, or a browser they name ("in my
  Chrome", "this tab", "the page I have open"). That is worker = "native", and the sub-goal says "the user's open tab".
  Browser menus, extensions, settings, downloads and uploads are native too.
- What a browser sub-goal finds (a price, an address) is handed to the later sub-goals by itself: do not plan copying
  or the clipboard for it. Write "the price found earlier" in the later sub-goal."""


# Not applications. Opening an app belongs to that app's own sub-goal, so these names are refused and
# the planner is asked again (same retry path as every other problem).
NOT_AN_APP = {"windows shell", "shell", "windows", "windows explorer shell", "start menu", "start", "taskbar",
              "desktop", "system", "operating system", "os", "computer", "pc", "screen"}


def _problems(item, i: int) -> List[str]:
    p = []
    if not isinstance(item, dict):
        return [f"item {i} is not an object"]
    for k in ("node", "app", "flag"):
        if not (isinstance(item.get(k), str) and item[k].strip()):
            p.append(f"item {i}: '{k}' missing or empty")
    if isinstance(item.get("flag"), str) and item["flag"].strip().lower().rstrip(".") in UNCHECKABLE:
        p.append(f"item {i}: flag {item['flag']!r} cannot be checked on screen; describe what is visible")
    if isinstance(item.get("app"), str) and item["app"].strip().lower() in NOT_AN_APP:
        p.append(f"item {i}: app {item['app']!r} is not an application; name the app being opened or used "
                 f"(opening an app is part of that app's own sub-goal)")
    st = item.get("steps")
    if not (isinstance(st, list) and 1 <= len(st) <= MAX_STEPS and all(isinstance(s, str) and s.strip() for s in st)):
        p.append(f"item {i}: 'steps' must be 1-{MAX_STEPS} non-empty strings")
    if item.get("worker", "native") not in ("native", "browser"):
        p.append(f"item {i}: worker must be 'native' or 'browser'")
    return p


def validate_plan(out) -> tuple:
    """-> (nodes, problems). nodes is normalised: ids, worker, depends_on, resource filled in."""
    if not isinstance(out, list) or not out:
        return [], ["the answer must be a non-empty JSON array of sub-goals"]
    if len(out) > MAX_NODES:
        return [], [f"too many sub-goals ({len(out)} > {MAX_NODES}); merge them"]
    problems = [x for i, item in enumerate(out) for x in _problems(item, i)]
    if problems:
        return [], problems
    nodes = []
    for i, item in enumerate(out):
        worker = item.get("worker", "native")
        nodes.append({
            "id": f"n{i + 1}", "node": item["node"].strip(), "app": item["app"].strip(),
            "worker": worker, "flag": item["flag"].strip(),
            "steps": [s.strip() for s in item["steps"]],
            # sequential for now; a real dependency graph can be written here later
            "depends_on": [f"n{i}"] if i else [],
            "resource": "desktop" if worker == "native" else "browser:default",
        })
    return nodes, []


def _screen_text(vision_ctx) -> str:
    if not vision_ctx:
        return "unknown"
    try:
        from vision.adapter import to_prompt
        return to_prompt(vision_ctx, limit=15)[:800]
    except Exception:                                         # noqa: BLE001
        return str(vision_ctx)[:500]


# ---- re-plan history ("explorative in-context RL", arXiv:2506.06303) ----------------------------------------
# A re-plan sees a few earlier attempts with a score from 0 to 1: the best two plus the most recent one, without
# duplicates, best LAST (models weigh the end of the prompt most). Full history is not shown: it makes the model
# repeat itself. Scores are heuristic (no extra model call).
MAX_BEST_ATTEMPTS = 2


def score_attempt(round_nodes: list, failed_result: Optional[dict]) -> float:
    """0..1 for one plan round: verified sub-goals count fully, the failed one counts 0.3 when at least one of
    its actions went through. A round that ended in a re-plan never scores 1."""
    round_nodes = [x for x in round_nodes or [] if isinstance(x, dict)]
    n = len(round_nodes) or 1
    verified = sum(1 for x in round_nodes if x.get("status") == "verified")
    partial = 0.0
    acts = failed_result.get("actions") or [] if isinstance(failed_result, dict) else []
    if any(str(a.get("result_status") or a.get("status") or "") in ("success", "dry_run") for a in acts
           if isinstance(a, dict)):
        partial = 0.3
    return round(min(0.95, (verified + partial) / n), 2)


def summarize_attempt(round_nodes: list, failed_node: Optional[dict], reason: Optional[str],
                      failed_result: Optional[dict]) -> str:
    """One line: the plan, how far it got, where and why it stopped, what the worker tried. No screen text."""
    round_nodes = [x for x in round_nodes or [] if isinstance(x, dict)]
    titles = [str(x.get("node") or "?") for x in round_nodes]
    verified = sum(1 for x in round_nodes if x.get("status") == "verified")
    kinds = {}
    for a in (failed_result.get("actions") or [] if isinstance(failed_result, dict) else []):
        if isinstance(a, dict) and a.get("action_type"):
            kinds[a["action_type"]] = kinds.get(a["action_type"], 0) + 1
    tried = ", ".join(f"{k} x{v}" for k, v in kinds.items()) or "no action"
    stop = failed_node.get("node") if isinstance(failed_node, dict) else (failed_node or "?")
    return (f"plan {titles} -> verified {verified}/{len(titles)}; stopped at {stop!r}: "
            f"{str(reason or 'unknown')[:160]}; tried: {tried}")


def select_attempts(attempts: list) -> list:
    """Best two by score + the most recent, de-duplicated (same summary keeps the higher score), best last."""
    valid = [a for a in attempts or [] if isinstance(a, dict) and a.get("summary")]
    if not valid:
        return []
    unique = {}
    for a in valid:
        key = a["summary"]
        if key not in unique or a.get("score", 0) > unique[key].get("score", 0):
            unique[key] = a
    pool = list(unique.values())
    recent = max(pool, key=lambda a: a.get("round", 0))
    best = sorted(pool, key=lambda a: (a.get("score", 0), a.get("round", 0)), reverse=True)[:MAX_BEST_ATTEMPTS]
    chosen = {id(a): a for a in best + [recent]}.values()
    return sorted(chosen, key=lambda a: (a.get("score", 0), a.get("round", 0)))      # best LAST


def attempts_block(attempts: list) -> str:
    chosen = select_attempts(attempts)
    if not chosen:
        return ""
    lines = ["Earlier attempts (score 0 = nothing worked, 1 = fully verified; best attempt last):"]
    lines += [f"- attempt {a.get('round')} (score {a.get('score', 0):.2f}): {a['summary']}" for a in chosen]
    lines.append("Do not repeat an approach that scored low. Build on what scored best, and change the part that "
                 "failed.")
    return "\n".join(lines)


class StrategyProvider:
    def plan(self, task: str, vision_ctx=None, memory_ctx=None, replan_ctx=None) -> List[dict]:
        raise NotImplementedError


class QwenProvider(StrategyProvider):
    def __init__(self, model="qwen3-vl-plus"):
        self.model = model

    def _user(self, task, vision_ctx, memory_ctx, replan_ctx) -> str:
        u = f"User request: {task}\n\nScreen right now:\n{_screen_text(vision_ctx)}"
        if memory_ctx:
            u += f"\n\nAlready done: {json.dumps(memory_ctx, default=str, ensure_ascii=False)[:400]}"
        if replan_ctx:
            done = [n.get("node") for n in replan_ctx.get("completed_nodes") or []]
            u += ("\n\nREPLAN: the previous plan failed."
                  f"\nFailed sub-goal: {replan_ctx.get('failed_node')}"
                  f"\nWhy: {replan_ctx.get('reason')}"
                  f"\nAlready completed (do not redo): {done}"
                  f"\nAttempt: {replan_ctx.get('attempt')}")
            history = attempts_block(replan_ctx.get("attempts") or [])
            if history:
                u += "\n\n" + history
        return u

    def plan(self, task: str, vision_ctx=None, memory_ctx=None, replan_ctx=None) -> List[dict]:
        user = self._user(task, vision_ctx, memory_ctx, replan_ctx)
        problems: List[str] = []
        for attempt in (1, 2):
            note = "" if not problems else \
                "\n\nYour previous answer was rejected:\n- " + "\n- ".join(problems) + "\nFix these and answer again."
            try:
                from gateway.performance import component
                extra = {"force_model": True} if os.getenv("NELLY_PLAN_MODEL") else {}
                with component("planner"):
                    out = llm.chat_json(SYSTEM + (BROWSER_NOTE if playwright_enabled() else ""), user + note, model=os.getenv("NELLY_PLAN_MODEL") or self.model,
                                        temperature=0.2, effort=os.getenv("NELLY_PLAN_REASONING_EFFORT", ""),
                                        **extra)
            except llm.LLMUnavailable as e:
                raise PlanError(f"planner has no model: {e}") from e
            except llm.LLMError as e:                         # 401 / 429 / timeout / unreachable: end clearly
                raise PlanError(f"planner cannot use the model: {e}") from None
            except ValueError as e:                           # not JSON
                problems = [str(e)]
                continue
            if isinstance(out, dict) and out.get("clarify"):
                raise PlanError("planner needs more information", clarify=clean_question(out["clarify"]))
            nodes, problems = validate_plan(out)
            if not problems:
                return nodes
        raise PlanError(f"planner gave no valid plan after 2 tries: {problems}")


def get_reasoning_provider() -> StrategyProvider:
    return QwenProvider()
