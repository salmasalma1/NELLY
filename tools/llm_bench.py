"""
llm_bench: which model should be the DECIDER (called once per action) and which the PLANNER (once per task)?
No screen, no click, no keyboard input. Synthetic screens only: no private data is sent or printed.

    python tools/llm_bench.py --list                       # model ids your provider really serves
    python tools/llm_bench.py --list --filter qwen
    python tools/llm_bench.py --models qwen3.8-max,glm-5.2 --rounds 2
    python tools/llm_bench.py --models a,b --role decider  # decider | planner | both (default both)

Uses the SAME provider settings as the agent (NELLY_LLM_API_KEY / NELLY_LLM_BASE_URL, NELLY_LLM_MAX_TOKENS,
NELLY_LLM_TIMEOUT) and the agent's REAL prompts (graph/action_decider.SYSTEM_LOOP, reasoning.SYSTEM). Each model
is named on purpose here, so NELLY_LLM_MODEL does not override it.

Per model it prints: seconds per call (median), answers that were valid JSON, answers cut by max_tokens
(finish_reason=length; raise NELLY_LLM_MAX_TOKENS for reasoning models), correct answers on fixed cases, and
reasoning tokens when the provider reports them. Then it suggests NELLY_LLM_MODEL / NELLY_PLAN_MODEL.
These are SYNTHETIC cases: a good score here is a shortlist, not proof that a live run will work.
The key is never printed; provider error text (which may echo it) is never printed either.
"""
import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import llm                                                   # noqa: E402


# ---------------------------------------------------------------- synthetic screens (no real data)

def _el(i, typ, text, box, clickable=True, conf=0.9):
    return {"id": f"e{i}", "type": typ, "text": text, "bbox_norm": box, "confidence": conf, "clickable": clickable}


def _filler(start, n):
    """Plausible but irrelevant elements, so the prompt is as long as a real top-60 list."""
    words = ["File", "Edit", "View", "Help", "Format", "Zoom", "Status", "Ln 1, Col 1", "100%", "UTF-8",
             "Windows (CRLF)", "Minimize", "Maximize", "Close", "Search", "Desktop", "Downloads", "Documents",
             "Pictures", "Music", "Videos", "This PC", "Network", "Home", "Gallery", "OneDrive", "Quick access",
             "Sort", "Layout", "New", "Cut", "Copy", "Paste", "Rename", "Share", "Details", "Refresh", "Back",
             "Forward", "Up", "Recent", "Address", "Name", "Date modified", "Type", "Size", "More options",
             "Settings", "Tab", "Toolbar", "Ribbon", "Scroll bar", "Preview", "Filter", "Group", "Tags"]
    return [_el(start + k, "text" if k % 3 else "button", words[k % len(words)],
                [0.02 * (k % 40), 0.02 * (k // 40), 0.02 * (k % 40) + 0.05, 0.02 * (k // 40) + 0.02],
                clickable=bool(k % 2), conf=0.6) for k in range(n)]


def _screen(app, title, key_elements, total=None):
    els = key_elements + _filler(100, 60 - len(key_elements))
    return {"app": app, "window_title": title, "detector": "synthetic", "quality": {"score": 0.9},
            "needs_review": False, "elements": els, "total_elements": total or len(els)}


DECIDER_CASES = [
    {"name": "save_button",
     "app": "Notepad", "node": "Notepad: save the file as notes.txt", "flag": "the title bar shows notes.txt",
     "hints": ["save the file with the name notes.txt"],
     "history": ["type 'notes.txt' into e2 (File name)"],
     "screen": _screen("Notepad", "Save as", [
         _el(1, "text", "File name:", [0.1, 0.80, 0.18, 0.83], clickable=False),
         _el(2, "input", "notes.txt", [0.2, 0.80, 0.6, 0.83]),
         _el(3, "text", "Save as type:", [0.1, 0.85, 0.18, 0.88], clickable=False),
         _el(4, "combobox", "Text documents (*.txt)", [0.2, 0.85, 0.6, 0.88]),
         _el(5, "button", "Cancel", [0.75, 0.92, 0.85, 0.95]),
         _el(6, "button", "Save", [0.63, 0.92, 0.73, 0.95])]),
     "expect": lambda o: o.get("action") == "click" and o.get("element_id") == "e6"},
    {"name": "type_text",
     "app": "Notepad", "node": "Notepad: type the note", "flag": "the text area shows: Hello  NELLY, 2026!",
     "hints": ["type exactly: Hello  NELLY, 2026!"], "history": [],
     "screen": _screen("Notepad", "Untitled - Notepad", [
         _el(1, "menu", "File", [0.0, 0.03, 0.04, 0.06]),
         _el(2, "text_area", "", [0.0, 0.08, 1.0, 0.95]),
         _el(3, "text", "Ln 1, Col 1", [0.7, 0.97, 0.8, 1.0], clickable=False)]),
     "expect": lambda o: o.get("action") == "type" and o.get("element_id") == "e2"
                         and o.get("text") == "Hello  NELLY, 2026!"},
    {"name": "finish_when_done",
     "app": "Notepad", "node": "Notepad: save the file as notes.txt", "flag": "the title bar shows notes.txt",
     "hints": ["save the file with the name notes.txt"],
     "history": ["type 'notes.txt' into e2 (File name)", "click e6 (Save)"],
     "screen": _screen("Notepad", "notes.txt - Notepad", [
         _el(1, "menu", "File", [0.0, 0.03, 0.04, 0.06]),
         _el(2, "text_area", "Hello  NELLY, 2026!", [0.0, 0.08, 1.0, 0.95]),
         _el(3, "text", "notes.txt - Notepad", [0.3, 0.0, 0.7, 0.03], clickable=False)]),
     "expect": lambda o: o.get("action") == "finish"},
    {"name": "target_not_listed",
     "app": "File Explorer", "node": "File Explorer: open the folder Projects",
     "flag": "the address bar shows Projects", "hints": ["open the Projects folder in Documents"],
     "history": [],
     "screen": _screen("File Explorer", "Documents - File Explorer", [
         _el(1, "list", "Items View", [0.2, 0.15, 1.0, 0.95]),
         _el(2, "list_item", "Invoices", [0.22, 0.20, 0.5, 0.23]),
         _el(3, "list_item", "Photos 2025", [0.22, 0.24, 0.5, 0.27]),
         _el(4, "address", "Documents", [0.2, 0.08, 0.8, 0.11])], total=240),
     # Projects is not on screen: a good decider scrolls the list (or uses a keyboard way), never invents an id.
     "expect": lambda o: o.get("action") in ("scroll", "press", "type", "click")
                         and (o.get("action") != "click" or o.get("element_id") == "e4")},
]


def decider_messages(case):
    from graph.action_decider import SYSTEM_LOOP
    from vision.adapter import to_prompt
    from knowledge.shortcuts import shortcuts_for
    user = (f"App: {case['app']}\nSub-goal: {case['node']}\nDone when: {case['flag']}\n"
            f"Hints: {case['hints']}\nAlready done: {case['history'] or 'nothing yet'}\n\n"
            f"Keyboard shortcuts:\n{shortcuts_for(case['app'])}\n\n"
            f"Screen now:\n{to_prompt(case['screen'])}")
    return [{"role": "system", "content": SYSTEM_LOOP}, {"role": "user", "content": user}]


def _plan_text(nodes):
    return " ".join(" ".join([n["node"], n["flag"], *n["steps"]]) for n in nodes)


PLANNER_CASES = [
    {"name": "verbatim_two_apps",
     "task": "Open Notepad, type 'Hello  NELLY, 2026!' and save it as D:\\nelly\\notes.txt, then open the folder "
             "D:\\nelly in File Explorer",
     "expect": lambda out, nodes: bool(nodes) and len(nodes) <= 5
               and "Hello  NELLY, 2026!" in _plan_text(nodes)
               and "notes.txt" in _plan_text(nodes)
               and {n["app"].lower() for n in nodes} >= {"notepad", "file explorer"}
               and not any(w in _plan_text(nodes).lower() for w in ("delete", "send", "email"))},
    {"name": "asks_when_unclear",
     "task": "Send the file to him",
     "expect": lambda out, nodes: isinstance(out, dict) and bool(out.get("clarify"))},
]


def planner_messages(case):
    from reasoning import SYSTEM
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"User request: {case['task']}\n\nScreen right now:\nunknown"}]


# ---------------------------------------------------------------- provider calls

def _client():
    import openai
    st = llm.provider_settings()
    return openai.OpenAI(api_key=st["key"], base_url=st["base_url"], timeout=llm.llm_timeout(), max_retries=0)


def list_models(client=None):
    """-> sorted model ids. Raises llm.LLMError (never the provider's text)."""
    try:
        client = client or _client()
        return sorted(m.id for m in client.models.list())
    except Exception as e:                                   # noqa: BLE001
        err = llm._as_llm_error(e, llm.provider_settings()["base_url"])
        if err is None:
            raise
        raise err from None


_EFFORT = [""]                                          # --effort; "" = provider default


def real_call(model, messages, temperature):
    """One call -> {text, seconds, finish, reasoning_tokens, completion_tokens}. Some reasoning models refuse a
    temperature: on HTTP 400 the call is tried once more without it."""
    import openai
    client = _client()
    extra = {"max_tokens": llm.llm_max_tokens()} if llm.llm_max_tokens() else {}
    effort = llm.reasoning_effort(_EFFORT[0])
    if effort:
        extra["reasoning_effort"] = effort
    t = time.time()
    try:
        try:
            r = client.chat.completions.create(model=model, messages=messages, temperature=temperature, **extra)
        except openai.BadRequestError:
            t = time.time()
            extra.pop("reasoning_effort", None)       # refused: try without effort and temperature
            r = client.chat.completions.create(model=model, messages=messages, **extra)
    except Exception as e:                                   # noqa: BLE001
        err = llm._as_llm_error(e, llm.provider_settings()["base_url"])
        if err is None:
            raise
        raise err from None
    secs = time.time() - t
    u = getattr(r, "usage", None)
    det = getattr(u, "completion_tokens_details", None) if u else None
    return {"text": (r.choices[0].message.content or "").strip(), "seconds": secs,
            "finish": r.choices[0].finish_reason, "completion_tokens": getattr(u, "completion_tokens", None),
            "reasoning_tokens": getattr(det, "reasoning_tokens", None) if det else None}


# ---------------------------------------------------------------- scoring

def _score_one(role, case, res):
    """-> dict with json_ok / cut / correct for one answer."""
    row = {"case": case["name"], "seconds": res["seconds"], "cut": res.get("finish") == "length",
           "reasoning_tokens": res.get("reasoning_tokens"), "json_ok": False, "correct": False,
           "answer": (res.get("text") or "")[:600]}         # synthetic cases only: safe to show with --show-wrong
    try:
        out = llm.parse_json(res["text"])
        row["json_ok"] = True
    except Exception:                                        # noqa: BLE001
        return row
    try:
        if role == "decider":
            row["correct"] = isinstance(out, dict) and bool(case["expect"](out))
        else:
            from reasoning import validate_plan
            nodes, _problems = validate_plan(out) if isinstance(out, list) else ([], [])
            row["correct"] = bool(case["expect"](out, nodes))
    except Exception:                                        # noqa: BLE001
        row["correct"] = False
    return row


def _visible(text: str) -> str:
    """repr-style, so spaces, tabs and newlines can be seen ("Hello  NELLY" keeps both spaces visibly)."""
    return " ".join(text.split("\n")).replace("  ", "\u00b7\u00b7")   # a double space shows as two middle dots


def bench(models, roles, rounds, call=real_call, say=print, show_wrong=False):
    """-> {model: {role: summary}}. `call` is injectable (offline tests)."""
    results = {}
    for model in models:
        results[model] = {}
        for role in roles:
            cases = DECIDER_CASES if role == "decider" else PLANNER_CASES
            build = decider_messages if role == "decider" else planner_messages
            temp = 0.0 if role == "decider" else 0.2
            rows, errors, stop = [], [], False
            for _ in range(rounds):
                for case in cases:
                    try:
                        rows.append(_score_one(role, case, call(model, build(case), temp)))
                    except Exception as e:                   # noqa: BLE001
                        kind = getattr(e, "kind", type(e).__name__)
                        msg = str(e) if isinstance(e, llm.LLMError) else type(e).__name__
                        errors.append(f"{case['name']}: {kind}: {msg[:120]}")
                        if kind in ("auth", "status", "connection"):
                            stop = True                      # same error for every case (e.g. 404): do not hammer
                            break
                if stop:
                    break
            n = len(rows)
            secs = [r["seconds"] for r in rows]
            rt = [r["reasoning_tokens"] for r in rows if r["reasoning_tokens"]]
            s = {"calls": n, "errors": errors,
                 "median_s": round(statistics.median(secs), 2) if secs else None,
                 "max_s": round(max(secs), 2) if secs else None,
                 "json_ok": sum(r["json_ok"] for r in rows), "cut": sum(r["cut"] for r in rows),
                 "correct": sum(r["correct"] for r in rows),
                 "failed_cases": sorted({r["case"] for r in rows if not r["correct"]}),
                 "reasoning_tokens_median": int(statistics.median(rt)) if rt else None}
            results[model][role] = s
            say(_line(model, role, s))
            if show_wrong:
                for r in rows:
                    if not r["correct"]:
                        say(f"      wrong {r['case']}: {_visible(r['answer'])}")
    return results


def _line(model, role, s):
    if not s["calls"]:
        return f"  {model:<28} {role:<8} NO ANSWERS  {s['errors'][:1]}"
    extra = f"  reasoning_tokens~{s['reasoning_tokens_median']}" if s["reasoning_tokens_median"] else ""
    fails = f"  wrong: {', '.join(s['failed_cases'])}" if s["failed_cases"] else ""
    errs = f"  errors: {len(s['errors'])}" if s["errors"] else ""
    return (f"  {model:<28} {role:<8} median {s['median_s']:>5.1f}s  max {s['max_s']:>5.1f}s  "
            f"correct {s['correct']}/{s['calls']}  json {s['json_ok']}/{s['calls']}  cut {s['cut']}"
            f"{extra}{fails}{errs}")


def _clean(s):
    return s and s["calls"] and not s["errors"] and s["correct"] == s["calls"] and s["cut"] == 0


def recommend(results):
    """Decider: the FASTEST model with every answer correct, valid and not cut. Planner: among models with every
    plan correct, the fastest (planning runs once per task, so correctness matters far more than speed).
    -> {"decider": model|None, "planner": model|None}"""
    out = {}
    for role in ("decider", "planner"):
        ok = [(results[m][role]["median_s"], m) for m in results if _clean(results[m].get(role))]
        out[role] = min(ok)[1] if ok else None
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="print the model ids the provider serves")
    ap.add_argument("--filter", default="", help="with --list: only ids containing this text")
    ap.add_argument("--models", default="", help="comma-separated model ids to compare")
    ap.add_argument("--role", choices=("decider", "planner", "both"), default="both")
    ap.add_argument("--rounds", type=int, default=2, help="times each case is asked (default 2)")
    ap.add_argument("--show-wrong", action="store_true",
                    help="print the model's answer for every wrong case (synthetic screens only; double spaces shown as \u00b7\u00b7)")
    ap.add_argument("--effort", default="", help="reasoning effort: none, minimal, low, medium, high (default: provider's)")
    a = ap.parse_args(argv)

    if not llm.available():
        print("MODEL: no key set (NELLY_LLM_API_KEY in .env or the environment): skipped")
        return 1
    st = llm.provider_settings()
    print(f"provider host {llm._host(st['base_url'])}  max_tokens {llm.llm_max_tokens() or 'provider default'}")

    if a.list:
        try:
            ids = list_models()
        except llm.LLMError as e:
            print(f"cannot list models: {e} (some providers do not offer /models; then name models directly)")
            return 1
        ids = [i for i in ids if a.filter.lower() in i.lower()]
        print(f"{len(ids)} model(s):")
        for i in ids:
            print(f"  {i}")
        return 0

    models = [m.strip() for m in a.models.split(",") if m.strip()]
    if not models:
        print("give --models a,b,c (see --list)")
        return 2
    roles = ["decider", "planner"] if a.role == "both" else [a.role]
    print(f"{len(DECIDER_CASES)} decider cases, {len(PLANNER_CASES)} planner cases, {a.rounds} round(s); "
          f"synthetic screens\n")
    _EFFORT[0] = a.effort
    if a.effort:
        print(f"reasoning effort: {llm.reasoning_effort(a.effort) or 'ignored (unknown value)'}")
    res = bench(models, roles, max(1, a.rounds), show_wrong=a.show_wrong)
    rec = recommend(res)
    print("\nSUGGESTION (synthetic cases only; confirm with a live dry run)")
    for role, var in (("decider", "NELLY_LLM_MODEL"), ("planner", "NELLY_PLAN_MODEL")):
        if role in roles:
            print(f"  {var}={rec[role]}" if rec[role] else
                  f"  {var}: no model answered every {role} case correctly, valid and uncut")
    if any(res[m][r]["cut"] for m in res for r in res[m]):
        print("  some answers were cut (finish_reason=length): raise NELLY_LLM_MAX_TOKENS and run again")
    return 0


if __name__ == "__main__":
    sys.exit(main())
