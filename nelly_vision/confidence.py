"""Rule-based perception confidence. No learned model: a few cheap signals, averaged with weights.

Per element (each signal in 0-1):
  det          detector score, mapped linearly from det_floor..det_good to 0..1
  ocr          mean OCR score of the text inside
  consistency  do detector and OCR agree? sane box size / shape? clean text?
  semantics    1 if we know what the element means (has text or a VLM description), else 0.4

Element confidence = weighted mean of the signals it has.

Per screen, no target: screen_confidence() (salient elements + reading quality);
the VLM runs only below screen_threshold.

Per screen, for a task target (e.g. "Search button"):
  relevance    text match between the target and each element's label
  ambiguous    two different elements match the target almost equally well

With a target, the gate sends the fast result on only when the best target element is
confident (>= gate_threshold), matched (relevance >= relevance_threshold) and not ambiguous.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from contracts.perception import ElementType

from .config import VisionConfig
from .geometry import containment, iou
from .types import Candidate

WEIGHTS = {"det": 0.24, "ocr": 0.24, "uia": 0.40, "consistency": 0.07, "semantics": 0.05}


# ---------------------------------------------------------------- text matching
def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[^\w\s]", " ", text).strip()


def _tokens(text: str) -> list[str]:
    return normalize(text).split()


GENERIC_UI_WORDS = frozenset(
    "a an the of in on to for and or with button icon tab window taskbar bar box field link item menu control element "
    "the outlined red".split())


# description word -> target words it stands for (standard Windows / browser glyph vocabulary only)
ICON_SYNONYMS = {
    "gear": ("settings",), "cog": ("settings",), "cogwheel": ("settings",),
    "magnifying": ("search",), "magnifier": ("search",), "lens": ("search",),
    "circular": ("refresh", "reload"), "reload": ("refresh",), "refresh": ("reload",),
    "x": ("close",), "cross": ("close",), "dash": ("minimize",), "minus": ("minimize",),
    "square": ("maximize", "restore"), "hamburger": ("navigation", "menu"),
    "plus": ("new", "add"), "trash": ("delete",), "bin": ("delete",), "scissors": ("cut",),
    "star": ("favorites", "favourites"), "microphone": ("voice",), "mic": ("voice",),
    "envelope": ("mail", "email"), "padlock": ("lock", "secure"),
}


def names_target(target: str, description: str) -> bool:
    """Does a description (e.g. the VLM's "what is this element") name the target? True when they share at least one
    content word (fuzzy, generic UI words ignored). "spotify logo" names "Spotify icon in the taskbar"; "toggle panel
    button" does not name "Terminal tab". Targets made only of generic words cannot be checked this way: False."""
    t = [w for w in _tokens(target) if w not in GENERIC_UI_WORDS]
    d = [w for w in _tokens(description) if w not in GENERIC_UI_WORDS]
    d += [syn for w in d for syn in ICON_SYNONYMS.get(w, ())]   # how standard Windows glyphs are described
    return any(w == x or (len(w) > 3 and SequenceMatcher(None, w, x).ratio() >= 0.85) for w in t for x in d)


MIN_LABEL_PRECISION = 0.5   # share of a label's words the target must account for (val, dataset v2, 16 Oct)
PARTIAL_LABEL_CAP = 0.7     # relevance ceiling below that share: under relevance_threshold (0.75), never grounds alone


def text_relevance(query: str, text: str) -> float:
    """0-1: how well an element label matches the target phrase.
    1.0 exact; high when every query word is in the label and the label is short.
    A near-miss word ("Download" for "Downloads") earns its similarity, not full credit, so
    an exact label always outranks it."""
    q, t = normalize(query), normalize(text)
    if not q or not t:
        return 0.0
    if q == t:
        return 1.0
    ratio = SequenceMatcher(None, q, t).ratio()
    qt, tt = _tokens(q), _tokens(t)
    credit = 0.0
    for w in qt:
        best = max((1.0 if w == x else SequenceMatcher(None, w, x).ratio() for x in tt), default=0.0)
        credit += best if best >= 0.85 else 0.0
    coverage = credit / len(qt)
    precision = min(1.0, credit / len(tt))
    rel = min(0.99, max(ratio, 0.75 * coverage + 0.25 * precision))
    content = {x for x in tt if x not in GENERIC_UI_WORDS} or set(tt)  # distinct; "the", "icon"... do not count
    if min(1.0, credit / len(content)) < MIN_LABEL_PRECISION:
        # the target is a small part of a longer label: an OCR line merged over several controls ("File Edit ... Run
        # ... Help") or a paragraph around a link. That box is not the target's box, so it must not ground it.
        rel = min(rel, PARTIAL_LABEL_CAP)
    return round(rel, 4)


# ---------------------------------------------------------------- element signals
def _det_signal(score: float, cfg: VisionConfig) -> float:
    return min(1.0, max(0.0, (score - cfg.det_floor) / (cfg.det_good - cfg.det_floor)))


def _text_quality(text: str) -> float:
    """Share of letters / digits / spaces; OCR garbage has many stray symbols."""
    if not text:
        return 0.0
    good = sum(ch.isalnum() or ch.isspace() for ch in text)
    return good / len(text)


def _consistency(c: Candidate, w: int, h: int, cfg: VisionConfig, scale: float) -> float:
    bw, bh = c.box[2] - c.box[0], c.box[3] - c.box[1]
    shape = 1.0
    if min(bw, bh) < 2 * cfg.min_box_px * scale:
        shape -= 0.3                              # very thin / tiny box
    if max(bw / max(bh, 1), bh / max(bw, 1)) > 25:
        shape -= 0.3                              # absurd aspect ratio
    if bw * bh > 0.25 * w * h:
        shape -= 0.3                              # a quarter of the screen is not one control
    parts = [max(0.0, shape)]
    if c.text:
        parts.append(_text_quality(c.text))
    if c.det_score is not None and c.text:
        parts.append(1.0)                         # detector and OCR agree on this region
    elif c.det_score is None and c.type == ElementType.TEXT:
        parts.append(0.8)                         # OCR only: fine for text, unknown if clickable
    if c.uia_score is not None:
        parts.append(1.0 if c.uia_enabled is True else 0.75)
    return sum(parts) / len(parts)


def score_elements(cands: list[Candidate], w: int, h: int, cfg: VisionConfig,
                   dpi_scale: float = 1.0) -> list[Candidate]:
    """Fill signals + confidence on every candidate (in place) and return them."""
    for c in cands:
        s: dict[str, float] = {}
        if c.det_score is not None:
            s["det"] = _det_signal(c.det_score, cfg)
        if c.ocr_score is not None:
            s["ocr"] = c.ocr_score
        if c.vlm_score is not None:
            s["vlm"] = c.vlm_score
        if c.uia_score is not None:
            s["uia"] = c.uia_score
        s["consistency"] = _consistency(c, w, h, cfg, dpi_scale)
        s["semantics"] = 1.0 if c.label else 0.4
        weights = {**WEIGHTS, "vlm": 0.25}
        total = sum(weights[k] for k in s)
        c.signals = {k: round(v, 4) for k, v in s.items()}
        c.confidence = round(sum(weights[k] * v for k, v in s.items()) / total, 4)
    return cands


# ---------------------------------------------------------------- screen level
@dataclass
class TargetMatch:
    index: int
    relevance: float      # text match 0-1 (x0.9 outside the active window)
    score: float          # relevance x element confidence
    rank: float           # relevance + 0.1 when the VLM grounded this element: used for ordering


@dataclass
class GateDecision:
    confidence: float                     # overall perception confidence (goes into the observation)
    use_vlm: bool
    reasons: list[str] = field(default_factory=list)
    matches: list[TargetMatch] = field(default_factory=list)   # best first
    uncertain: list[int] = field(default_factory=list)         # candidate indices worth a VLM look


def _salient(c: Candidate, cfg: VisionConfig) -> bool:
    """Elements that carry information: any text, or a detector box that is not a weak guess."""
    return bool(c.label) or (c.det_score or 0) >= cfg.salient_det or c.uia_score is not None or c.source == "vlm"


def screen_confidence(cands: list[Candidate], cfg: VisionConfig) -> float:
    """Screen-level score for "can the planner trust this observation?" (no target known).

    0.6 x mean confidence of salient elements  +  0.4 x reading quality
    reading = mean known OCR score x min(1, text lines / min_text_lines): a normal UI shows plenty of
    text, a blurred, tiny or unusual screen does not. Weak detector guesses are ignored, so
    they do not drag the score down.
    """
    sal = [c for c in cands if _salient(c, cfg)]
    if not sal:
        return 0.0
    mean_sal = sum(c.confidence for c in sal) / len(sal)
    texts = [c for c in cands if c.text]
    scored = [c.ocr_score for c in texts if c.ocr_score is not None]
    if texts and not scored:   # text read by an engine without scores: unknown quality, not zero
        return round(mean_sal, 4)
    reading = (sum(scored) / len(scored)) * min(1.0, len(texts) / cfg.min_text_lines) if texts else 0.0
    return round(0.6 * mean_sal + 0.4 * reading, 4)


def _actionability_rank(candidate: Candidate) -> int:
    """Prefer an enabled native interactive UIA role over text leaves and aliases."""
    from .uia import is_interactive_control

    native_actionable_role = is_interactive_control(candidate.control_type or "")
    if (candidate.clickable is True and candidate.uia_score is not None
            and candidate.uia_enabled is True and candidate.uia_offscreen is not True
            and native_actionable_role):
        return 5
    # A learned detector can independently establish an actionable visual region even if
    # UIA attached a non-interactive Text child to the same region. This is weaker than a
    # native UIA role, but stronger than OCR/UIA text alone.
    if (candidate.clickable is True and candidate.det_score is not None
            and candidate.type in {ElementType.BUTTON, ElementType.MENU_ITEM, ElementType.LINK,
                                   ElementType.INPUT, ElementType.CHECKBOX, ElementType.TAB}):
        return 3
    if candidate.clickable is True and candidate.uia_score is None:
        return 2
    if candidate.clickable is True and candidate.uia_score is not None:
        return 1
    if candidate.clickable is None:
        return 1
    return 0


def _same_control_alias(first: Candidate, second: Candidate) -> bool:
    """Return True for same-label boxes describing one physical control.

    IoU alone is insufficient for UIA: an accessible Button often has a generous
    bounding rectangle while its child Text and OCR word occupy a much tighter box.
    We therefore also accept strong containment when the boxes share a near-identical
    centre and the parent is not an implausibly large container.
    """
    from math import hypot, sqrt
    from .geometry import area, center

    first_label = normalize(first.label)
    second_label = normalize(second.label)
    if not first_label or first_label != second_label:
        return False
    if iou(first.box, second.box) >= 0.62:
        return True

    first_in_second = containment(first.box, second.box)
    second_in_first = containment(second.box, first.box)
    if max(first_in_second, second_in_first) < 0.92:
        return False

    inner, outer = ((first.box, second.box) if first_in_second >= second_in_first
                    else (second.box, first.box))
    inner_area, outer_area = area(inner), area(outer)
    if inner_area <= 0 or outer_area / inner_area > 8.0:
        return False

    ix, iy = center(inner)
    ox, oy = center(outer)
    # A nested word/control label should be centred in its clickable parent.
    centre_distance = hypot(ix - ox, iy - oy)
    return centre_distance <= max(6.0, 0.20 * sqrt(outer_area))


def collapse_target_aliases(cands: list[Candidate], matches: list[TargetMatch]) -> list[TargetMatch]:
    """Collapse OCR/UIA/detector aliases of the same labelled control.

    The representative is chosen by actionability first, then UIA quality, match rank,
    confidence and finally tighter geometry. This prevents a high-confidence UIA Text
    child from shadowing its enabled, clickable UIA Button parent.
    """
    groups: list[list[TargetMatch]] = []
    for match in matches:
        candidate = cands[match.index]
        group = next((items for items in groups
                      if any(_same_control_alias(candidate, cands[item.index]) for item in items)), None)
        if group is None:
            groups.append([match])
        else:
            group.append(match)

    representatives: list[TargetMatch] = []
    from .geometry import area
    for group in groups:
        chosen = max(
            group,
            key=lambda m: (
                _actionability_rank(cands[m.index]),
                1 if cands[m.index].uia_enabled is True else 0,
                float(cands[m.index].uia_score or 0.0),
                m.rank,
                m.score,
                cands[m.index].confidence,
                -area(cands[m.index].box),
            ),
        )
        representatives.append(chosen)

    return sorted(representatives, key=lambda m: (-m.rank, -m.score,
                                                   -_actionability_rank(cands[m.index]),
                                                   not cands[m.index].native_word))


def match_target(cands: list[Candidate], target: str, region=None) -> list[TargetMatch]:
    """Candidates whose label matches the target, with same-control aliases collapsed.

    Elements inside `region` (active window, pixel box) win ties over elements outside
    (e.g. the taskbar), and an element the VLM grounded wins ties over one it did not.
    """
    out = []
    for i, c in enumerate(cands):
        rel = c.relevance(target)
        if rel <= 0:
            continue
        if region is not None and containment(c.box, region) < 0.5:
            rel *= 0.9
        out.append(TargetMatch(i, round(rel, 4), round(rel * c.confidence, 4),
                               rel + (0.1 if c.grounded else 0.0)))
    # Collapse detector/UIA/OCR boxes for the same control BEFORE testing ambiguity.
    # Different controls with the same label remain separate groups and still trigger VLM.
    return collapse_target_aliases(cands, out)


def decide(cands: list[Candidate], cfg: VisionConfig, target: str | None = None,
           region=None) -> GateDecision:
    """Overall confidence + whether the VLM fallback should run, and on which candidates."""
    if not cands:
        return GateDecision(0.0, True, ["nothing detected"])

    screen_conf = screen_confidence(cands, cfg)
    reasons: list[str] = []
    # textless icons: localised, but we cannot say what they are
    unknown = [i for i, c in enumerate(cands) if not c.label and c.clickable and _salient(c, cfg)]
    low = [i for i, c in enumerate(cands) if c.confidence < cfg.gate_threshold and _salient(c, cfg)]

    if target is None:
        use_vlm = screen_conf < cfg.screen_threshold
        if use_vlm:
            reasons.append(f"screen confidence {screen_conf:.2f} < {cfg.screen_threshold}")
        return GateDecision(round(screen_conf, 4), use_vlm, reasons, [], sorted(set(unknown) | set(low)))

    matches = match_target(cands, target, region)
    good = [m for m in matches if m.relevance >= cfg.relevance_threshold]
    if not good:
        reasons.append(f"target {target!r} not matched by text")
        conf = min(screen_conf, matches[0].score if matches else 0.0)
        return GateDecision(round(conf, 4), True, reasons, matches[:5], unknown or low)

    best = good[0]
    conf = best.score   # with a target, the target element's confidence is what matters
    use_vlm = False
    uncertain: list[int] = []
    if cands[best.index].confidence < cfg.gate_threshold:
        use_vlm = True
        reasons.append(f"target element confidence {cands[best.index].confidence:.2f} < {cfg.gate_threshold}")
        uncertain.append(best.index)
    rivals = [m for m in good[1:] if best.rank - m.rank <= cfg.ambiguity_margin
              and iou(cands[m.index].box, cands[best.index].box) < 0.3]
    if rivals:
        use_vlm = True
        conf = min(conf, 0.5)
        reasons.append(f"ambiguous: {1 + len(rivals)} elements match {target!r}")
        uncertain += [best.index] + [m.index for m in rivals]
    return GateDecision(round(conf, 4), use_vlm, reasons, good[:5], sorted(set(uncertain)))
