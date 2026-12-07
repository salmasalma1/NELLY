"""
Vision adapter — the orchestrator side of the vision package boundary.

The contract is the vision package's ScreenObservation (v0.3). We do NOT rename its fields or convert its boxes:
elements keep their own names (`id`, `type`, `text`, `bbox_norm` = [x1, y1, x2, y2] as 0..1 fractions
of the screenshot, `confidence`, `clickable` = True | False | None (None = not sure), `source`, `provenance`...).

What this module adds is only ours:
  1. a deterministic QUALITY GATE: is this screen trustworthy enough to act on? If not, the worker
     must re-look / ask / escalate, never act blind.
  2. `is_usable(el)`: ONE place that says whether an element may be acted on.
  3. `to_prompt(ctx)`: a compact table of the screen for the LLM.
  4. `fake_observation(app)`: a screen that is NOT real, always labelled as fake.

Click POINTS are never computed from a box here. They come from the vision package's
CoordinateManager.resolve_target_point() on the executor side.
"""
import os
from typing import Optional


def _top_n() -> int:
    """How many elements the model sees (NELLY_TOP_ELEMENTS, default 60, 10 to 200). More = more tokens and time."""
    try:
        return min(200, max(10, int(os.getenv("NELLY_TOP_ELEMENTS", "60"))))
    except ValueError:
        return 60


TOP_N = _top_n()

# Element types the vision package's contract allows (v0.3).
ELEMENT_TYPES = ("text", "icon", "button", "input", "checkbox", "link", "menu_item", "tab", "image", "other")
# `clickable` can be None (the vision package: not sure; the string "unknown" is treated the same). We may TRY these types anyway, because
# controls of these kinds are meant to be pressed; Verify checks the screen afterwards.
INTERACTIVE_TYPES = ("button", "link", "input", "checkbox", "menu_item", "tab")

# The detector paths that mean "the learned model did not run".
WEAK_DETECTORS = ("edge-proposals", "none", "fake")

BLUR_HINTS = ("blur", "unclear", "low contrast", "illegible", "smudge", "not clear")


def is_usable(el: dict) -> bool:
    """
    May the worker act on this element?
      clickable True      -> yes
      clickable False     -> no
      clickable None      -> only for interactive types (we try, then Verify looks at the screen)
    """
    if el.get("uia_enabled") is False:                 # Windows says the control is disabled (schema 0.4)
        return False
    c = el.get("clickable")
    if c is True:
        return True
    if c is False:
        return False
    # None or "unknown": no evidence either way; the kind (the vision package's type, or Windows' control type) decides
    return element_kind(el) in INTERACTIVE_TYPES


# Windows UI Automation control types (schema 0.4 `control_type`) -> our element types. Windows names the kind
# of every control, so a box from a single-class detector still gets a kind when UIA matched it.
UIA_KINDS = {"button": "button", "splitbutton": "button", "edit": "input", "combobox": "input",
             "document": "input", "hyperlink": "link", "checkbox": "checkbox", "radiobutton": "checkbox",
             "menuitem": "menu_item", "tabitem": "tab", "listitem": "list_item", "treeitem": "list_item",
             "text": "text", "image": "image"}


def element_kind(el: dict) -> str:
    """The element's kind: the vision package's `type` when it is specific, otherwise Windows' UIA control type, otherwise
    the vision package's type as it is ("icon", "other", ...)."""
    t = str(el.get("type") or "")
    if t in INTERACTIVE_TYPES or t == "text":
        return t
    ct = str(el.get("control_type") or "").lower().replace(" ", "").replace("_", "")
    if ct.endswith("control"):
        ct = ct[:-7]
    return UIA_KINDS.get(ct, t)


# --- target matching (shared by normalize, grounding and the decider) ------------------

STOP = {"the", "a", "an", "in", "on", "to", "of", "and", "then", "please", "with", "into"}
# The action word a step usually starts with; it says what to do, not which element.
ACTION_WORDS = {"type", "write", "enter", "paste", "click", "press", "open", "select", "save", "close",
                "search", "send", "tap", "choose"}


_AR_STOP = {"من", "في", "على", "الى", "إلى", "عن", "مع", "ثم", "هذا", "هذه", "ال", "لو", "بعد", "قبل"}
_AR_ACTION = {"اضغط", "انقر", "اكتب", "افتح", "اختر", "احفظ", "الصق", "ادخل"}


def _norm_text(s) -> str:
    """Unicode-aware lower case; Arabic diacritics and tatweel removed, alef/yaa variants unified (adapted from the vision and execution code)."""
    import re
    import unicodedata
    value = unicodedata.normalize("NFKC", str(s or "")).casefold()
    value = re.sub(r"[\u064B-\u0670\u065F\u0640]", "", value)
    return value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي"}))


def _words(s) -> list:
    import re
    stop = STOP | {_norm_text(w) for w in _AR_STOP}
    return [t for t in re.findall(r"[^\W_]+", _norm_text(s)) if len(t) > 1 and t not in stop]


def tokens(s: Optional[str]) -> set:
    """Words of a text, English or Arabic."""
    return set(_words(s)) if s else set()


def target_words(target: Optional[str]) -> set:
    """The words that name the element: the step's tokens without its leading action word
    ('click Save' -> {'save'}, 'save the file' -> {'file'}, 'اضغط حفظ' -> {'حفظ'})."""
    words = _words(target)
    if words and words[0] in ACTION_WORDS | {_norm_text(w) for w in _AR_ACTION}:
        words = words[1:]
    return set(words)


def matches_target(el: dict, target: Optional[str]) -> bool:
    """The element's own text shares a naming word with the target."""
    return bool(target_words(target) & tokens(el.get("text")))


def usable_for(el: dict, target: Optional[str] = None, any_text: bool = False) -> bool:
    """is_usable(), plus: a `text` element with clickable=None is usable when its text matches the target
    (the vision package often returns a control's label only as OCR text, e.g. a menu bar line). any_text=True (double click):
    a file or folder row is read as plain text, and the model picks it by looking, so any text element whose
    clickable is not False is accepted; the target guard, Safety and Verify still apply."""
    if is_usable(el):
        return True
    if any_text and el.get("type") == "text" and el.get("clickable") in (None, "unknown"):
        return True
    return (el.get("type") == "text" and el.get("clickable") in (None, "unknown") and matches_target(el, target))


# --- quality gate -----------------------------------------------------------

def _conf(value) -> float:
    """A confidence as a number in 0..1; missing, malformed or NaN -> 0 (never crashes perception)."""
    import math
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return max(0.0, min(1.0, v)) if math.isfinite(v) else 0.0


def assess_quality(obs: dict, elements: list) -> dict:
    """
    Deterministic (not model-based) readability check on one ScreenObservation.
    Fixed thresholds: auditable and repeatable. A VLM never decides "is this clear" for us.
    """
    reasons, score = [], 1.0
    obs = obs if isinstance(obs, dict) else {}
    perception = obs.get("perception") if isinstance(obs.get("perception"), dict) else {}
    elements = [e for e in elements if isinstance(e, dict)] if isinstance(elements, list) else []

    if not elements:
        reasons.append("no_elements")
        score = 0.0
    else:
        confs = [_conf(e.get("confidence")) for e in elements]
        avg = sum(confs) / len(confs)
        low = sum(1 for c in confs if c < 0.5) / len(confs)
        if avg < 0.45:
            reasons.append(f"low_avg_confidence:{avg:.2f}")
            score -= 0.4
        if low > 0.7:
            reasons.append(f"mostly_low_confidence:{low:.0%}")
            score -= 0.3
        if not any(is_usable(e) for e in elements):
            reasons.append("nothing_usable_on_screen")
            score -= 0.3

    overall = obs.get("confidence")
    if isinstance(overall, (int, float)) and not isinstance(overall, bool) and _conf(overall) < 0.4:
        reasons.append(f"low_overall_confidence:{overall:.2f}")
        score -= 0.3

    detector = perception.get("detector")
    if detector in WEAK_DETECTORS:
        reasons.append(f"weak_detector:{detector}")           # the trained model did NOT run
        score = min(score - 0.4, 0.5)                          # never "clear" on its own

    if not isinstance(obs.get("window"), dict) or not obs.get("window"):
        reasons.append("no_active_window")                    # vision silently captured the whole screen
        score -= 0.2

    if perception.get("vlm_error"):
        reasons.append("vlm_error")

    warnings = obs.get("warnings") if isinstance(obs.get("warnings"), (list, tuple)) else []
    for w in warnings:
        if any(h in str(w).lower() for h in BLUR_HINTS):
            reasons.append(f"vision_warning:{w}")
            score -= 0.3

    score = max(0.0, min(1.0, round(score, 2)))
    return {"clear": score >= 0.6, "score": score, "reasons": reasons}


# --- main entry -------------------------------------------------------------

def normalize(obs: Optional[dict], source: str = "nelly_vision", target: Optional[str] = None) -> dict:
    """
    ScreenObservation (as a plain dict) -> the context the worker and the decider read.
    Elements are the vision package's own dicts, untouched, only ordered and cut to the top N for the model's prompt;
    `all_elements` keeps the full list, which is what grounding searches. With a `target`, the elements whose
    text matches it come first, so they are always among the N the model sees.
    Never raises: anything that is not an observation becomes needs_review.
    """
    if not isinstance(obs, dict):
        return failed_context("no_vision_payload", source)

    raw = obs.get("elements") if isinstance(obs.get("elements"), list) else []
    elements = [e for e in raw if isinstance(e, dict)]
    # target matches first, then usable, then the most confident; ties keep the vision package's reading order
    ranked = sorted(enumerate(elements), key=lambda p: (not matches_target(p[1], target),
                                                       not usable_for(p[1], target),
                                                       -_conf(p[1].get("confidence")), p[0]))
    top = [e for _, e in ranked[:TOP_N]]

    quality = assess_quality(obs, top)
    window = obs.get("window") if isinstance(obs.get("window"), dict) else {}
    perception = obs.get("perception") if isinstance(obs.get("perception"), dict) else {}
    layer_errors = perception.get("layer_errors") if isinstance(perception.get("layer_errors"), dict) else {}
    # a layer that failed (UIA, OCR, ...) is reported, not hidden; the quality gate still decides on the rest
    partial = ("partial_perception_failure: " + "; ".join(f"{k}={str(v)[:180]}"
                                                         for k, v in sorted(layer_errors.items())[:4])
               if layer_errors else None)
    return {
        "screenshot_id": obs.get("screenshot_id"),
        "schema_version": obs.get("schema_version"),
        "app": window.get("process"),
        "window_title": window.get("title"),
        "elements": top,
        "all_elements": elements,           # grounding searches all of them, not only the top N
        "total_elements": len(elements),
        "truncated": len(elements) > TOP_N,
        "confidence": obs.get("confidence"),
        "detector": perception.get("detector"),
        "vlm_used": obs.get("vlm_used"),
        "warnings": list(obs.get("warnings") if isinstance(obs.get("warnings"), (list, tuple)) else []),
        "error": partial,
        "perception_layers": {                # schema 0.4: which layers ran (UIA, Win32, detector, OCR)
            "attempted": list(perception.get("layers_attempted") or []),
            "succeeded": list(perception.get("layers_succeeded") or []),
            "uia_status": perception.get("uia_status"), "uia_count": perception.get("uia_element_count"),
            "win32_status": perception.get("win32_state_status"), "errors": dict(layer_errors),
        } if perception.get("layers_attempted") or layer_errors else None,
        "quality": quality,
        "needs_review": not quality["clear"],
        "vision_source": source,
        "window": window or None,           # process + bounds: the target guard checks clicks against them
        "screen": obs.get("screen") if isinstance(obs.get("screen"), dict) else None,   # screenshot frame on the desktop (bbox_norm -> pixels)
    }


def failed_context(reason: str, source: str = "nelly_vision") -> dict:
    """A screen we could not read. The worker must stop and ask; it must never act on this."""
    return {
        "screenshot_id": None, "schema_version": None, "app": None, "window_title": None,
        "elements": [], "all_elements": [], "total_elements": 0, "truncated": False, "confidence": 0.0, "detector": None, "vlm_used": False,
        "warnings": [reason], "error": reason,
        "quality": {"clear": False, "score": 0.0, "reasons": [reason]},
        "needs_review": True, "vision_source": source,
    }


# --- fake screen (no vision installed; dry runs and offline tests only) -----

def fake_observation(app: str, target: str = "button") -> dict:
    """
    A ScreenObservation-shaped screen that is NOT real. It exists so the rest of the system can be
    exercised without the vision package, and it says so everywhere: the detector is "fake" and a
    warning is attached. Never mistake it for a real screen.
    """
    return {
        "schema_version": "0.3",
        "screenshot_id": "fake-screenshot",
        "window": {"title": f"{app} (FAKE SCREEN)", "process": app},
        "elements": [{
            "id": "e1", "type": "button", "text": target,
            "bbox_norm": [0.31, 0.45, 0.39, 0.50],
            "confidence": 0.82, "clickable": True, "source": "fast",
        }],
        "confidence": 0.82,
        "warnings": ["FAKE SCREEN: not real perception (the vision package is not installed)"],
        "perception": {"detector": "fake"},
        "vlm_used": False,
    }


# --- prompt compaction (what the Brain actually sees) -----------------------

def rerank(ctx: dict, goal_text: str, limit: Optional[int] = None) -> dict:
    """The elements the model will see, most relevant to the goal first: more words shared with the goal text
    (sub-goal, done-when, hints) first, then usable, then the most confident; ties keep the vision package's order.
    Works on all_elements, so something that was cut earlier can come back. Returns a new context."""
    if not isinstance(ctx, dict):
        return ctx
    els = [e for e in (ctx.get("all_elements") or ctx.get("elements") or []) if isinstance(e, dict)]
    # Elements outside the observed window (taskbar, other apps) can never be clicked: the target guard
    # refuses them (target_outside_window). Hide them from the model so it does not pick them; when the
    # window or the screen frame is unknown, keep everything (there is nothing to compare against).
    win = ctx.get("window") if isinstance(ctx.get("window"), dict) else {}
    screen = ctx.get("screen") if isinstance(ctx.get("screen"), dict) else {}
    bounds = win.get("bounds")
    try:
        if isinstance(bounds, (list, tuple)) and len(bounds) == 4 and screen.get("w") and screen.get("h"):
            wl, wt, wr, wb = (float(v) for v in bounds)
            sw, sh = float(screen["w"]), float(screen["h"])
            sx, sy = float(screen.get("left", 0) or 0), float(screen.get("top", 0) or 0)
            if wr > wl and wb > wt and sw > 0 and sh > 0:
                inside = []
                for e in els:
                    box = e.get("bbox_norm")
                    if not isinstance(box, (list, tuple)) or len(box) != 4:
                        inside.append(e)                       # no box: the guard will decide later
                        continue
                    x1, y1, x2, y2 = (float(v) for v in box)
                    cx, cy = sx + (x1 + x2) * 0.5 * sw, sy + (y1 + y2) * 0.5 * sh
                    if wl <= cx < wr and wt <= cy < wb:
                        inside.append(e)
                if inside:                                     # an empty list would blind the model: keep the full one
                    els = inside
    except (TypeError, ValueError, OverflowError):
        pass
    words = target_words(goal_text) | {t for t in tokens(goal_text)}
    ranked = sorted(enumerate(els), key=lambda p: (-len(words & tokens(p[1].get("text"))),
                                                   not usable_for(p[1], goal_text),
                                                   -_conf(p[1].get("confidence")), p[0]))
    top = [e for _, e in ranked[: (limit or TOP_N)]]
    return {**ctx, "elements": top, "truncated": len(els) > len(top)}


def to_prompt(ctx: Optional[dict], limit: int = TOP_N) -> str:
    """Compact screen text for the LLM: one line per element, ids exactly as the vision package numbered them."""
    if not isinstance(ctx, dict):
        return "no screen"
    q = ctx.get("quality") if isinstance(ctx.get("quality"), dict) else {}
    lines = [
        f"app={ctx.get('app')} window={ctx.get('window_title')} detector={ctx.get('detector')} "
        f"quality={q.get('score')} needs_review={ctx.get('needs_review')}",
    ]
    layers = ctx.get("perception_layers") if isinstance(ctx.get("perception_layers"), dict) else None
    if layers:
        lines.append(f"layers: ran={layers.get('succeeded')} uia={layers.get('uia_status')}"
                     + (f" errors={sorted(layers['errors'])}" if layers.get("errors") else ""))
    shown, total = min(limit, len(ctx.get("elements") or [])), ctx.get("total_elements")
    if total and total > shown:
        lines.append(f"(showing the {shown} most relevant of {total} elements; if the target is not listed, "
                     f"scroll or use a keyboard shortcut)")
    for e in [x for x in (ctx.get("elements") or []) if isinstance(x, dict)][:limit]:
        try:
            box = [round(float(v), 2) for v in (e.get("bbox_norm") or [])]
        except (TypeError, ValueError, OverflowError):
            box = []
        kind = element_kind(e)
        uia = []                                               # Windows' own facts, only when it gave them
        if e.get("control_type"):
            uia.append(f"control={e['control_type']}")
        if e.get("uia_enabled") is False:
            uia.append("disabled")
        if e.get("uia_has_keyboard_focus"):
            uia.append("focused")
        lines.append(f"{e.get('id')} {kind} {e.get('text')!r} {box} "
                     f"conf={e.get('confidence')} clickable={e.get('clickable')}"
                     + (" " + " ".join(uia) if uia else ""))
    g = ctx.get("grounding") or {}
    if g.get("element_id"):                                   # F3: the vision package's own answer for the target
        lines.append(f"vision grounding for {g.get('target')!r}: {g['element_id']} ({g.get('status')}, "
                     f"confidence {g.get('confidence')})")
    if ctx.get("warnings"):
        lines.append(f"warnings={ctx['warnings']}")
    return "\n".join(lines)
