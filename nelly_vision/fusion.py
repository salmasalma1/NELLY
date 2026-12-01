"""Fast layer, step 2: merge detector boxes and OCR lines into element candidates.

Rules:
- duplicate detector boxes (IoU > dedup_iou) keep the higher score; tiny and huge boxes go
- duplicate OCR lines (same place, read twice, e.g. by the en and ar recognisers) keep the better one
- an OCR line belongs to the smallest detector box that holds most of it (text_in_box)
- a box holding container_lines or more OCR lines is a panel, not a control: dropped, its
  lines stay separate text elements
- OCR lines that belong to no box become text elements
- element type comes from the detector class when it has several classes, else from shape + text
- edge proposals (no learned detector) that touch OCR text are dropped: text is already covered
"""
from __future__ import annotations

import re

from contracts.perception import ElementType

from .config import VisionConfig
from .geometry import area, containment, iou, reading_order
from .types import Candidate, Detection, OcrLine

LABEL_TYPES: dict[str, ElementType] = {
    "button": ElementType.BUTTON, "icon": ElementType.ICON, "image": ElementType.IMAGE,
    "input": ElementType.INPUT, "textbox": ElementType.INPUT, "text_field": ElementType.INPUT,
    "edit": ElementType.INPUT, "combobox": ElementType.INPUT, "dropdown": ElementType.INPUT,
    "checkbox": ElementType.CHECKBOX, "radio": ElementType.CHECKBOX, "switch": ElementType.CHECKBOX,
    "link": ElementType.LINK, "menu_item": ElementType.MENU_ITEM, "menu": ElementType.MENU_ITEM,
    "tab": ElementType.TAB, "text": ElementType.TEXT,
}
CLICKABLE_TYPES = {ElementType.BUTTON, ElementType.ICON, ElementType.INPUT, ElementType.CHECKBOX,
                   ElementType.LINK, ElementType.MENU_ITEM, ElementType.TAB}
_URL = re.compile(r"^(https?://|www\.)\S+$|^\S+\.(com|org|net|io|gov|edu|eg)(/\S*)?$", re.I)
ICON_MAX_SIDE_PX = 100  # at 100 % scaling


def _join(lines: list[OcrLine]) -> str:
    return " ".join(lines[i].text for i in reading_order([ln.box for ln in lines]))


def _dedup(dets: list[Detection], cfg: VisionConfig, w: int, h: int, scale: float) -> list[Detection]:
    min_px = cfg.min_box_px * scale
    kept: list[Detection] = []
    for d in sorted(dets, key=lambda d: -d.score):
        bw, bh = d.box[2] - d.box[0], d.box[3] - d.box[1]
        if bw < min_px or bh < min_px or area(d.box) > 0.5 * w * h:
            continue
        if all(iou(d.box, k.box) <= cfg.dedup_iou for k in kept):
            kept.append(d)
    return kept


def _score_key(ln: OcrLine) -> float:
    return ln.score if ln.score is not None else 0.5   # unknown sorts in the middle


def dedup_lines(lines: list[OcrLine], iou_same_text: float = 0.5, iou_any: float = 0.8) -> list[OcrLine]:
    """Drop OCR lines that repeat another line: overlapping with the same text, or nearly the
    same box whatever the text (keeps the higher score; unknown scores count as 0.5)."""
    from .confidence import normalize
    kept: list[OcrLine] = []
    for ln in sorted(lines, key=lambda ln: -_score_key(ln)):
        dup = any(iou(ln.box, k.box) >= iou_any or
                  (iou(ln.box, k.box) >= iou_same_text and normalize(ln.text) == normalize(k.text)) for k in kept)
        if not dup:
            kept.append(ln)
    return kept


def _mean_score(lines: list[OcrLine]) -> float | None:
    known = [ln.score for ln in lines if ln.score is not None]
    return sum(known) / len(known) if known else None


def _infer_type(det: Detection, text: str, scale: float) -> ElementType:
    t = LABEL_TYPES.get(det.label.lower())
    if t is not None and not (t == ElementType.ICON and text):
        return t
    if text:  # single-class detector ("icon") with text inside: a labelled control
        return ElementType.BUTTON if len(text.split()) <= 5 else ElementType.TEXT
    bw, bh = det.box[2] - det.box[0], det.box[3] - det.box[1]
    if max(bw, bh) <= ICON_MAX_SIDE_PX * scale:
        return ElementType.ICON
    if bw / max(bh, 1) >= 4:
        return ElementType.INPUT
    return ElementType.IMAGE


def fuse(detections: list[Detection], lines: list[OcrLine], w: int, h: int,
         cfg: VisionConfig, dpi_scale: float = 1.0) -> list[Candidate]:
    lines = dedup_lines(lines)
    # edge proposals only stand in for icons: any that touch OCR text are parts of glyphs / words
    detections = [d for d in detections if d.label != "proposal" or not any(
        iou(d.box, ln.box) > 0.05 or containment(d.box, ln.box) > 0.3 or containment(ln.box, d.box) > 0.3
        for ln in lines)]
    dets = _dedup(detections, cfg, w, h, dpi_scale)

    # which boxes are panels (hold too many lines)?
    inside = [[j for j, ln in enumerate(lines) if containment(ln.box, d.box) >= cfg.text_in_box] for d in dets]
    controls = [i for i, js in enumerate(inside) if len(js) < cfg.container_lines]

    # each line goes to the smallest control box that holds it
    owner: dict[int, int] = {}
    for i in sorted(controls, key=lambda i: area(dets[i].box)):
        for j in inside[i]:
            owner.setdefault(j, i)

    out: list[Candidate] = []
    for i in controls:
        d = dets[i]
        own = [lines[j] for j, o in owner.items() if o == i]
        text = _join(own) if own else ""
        etype = _infer_type(d, text, dpi_scale)
        # the detector was trained on interactable regions, so a text box it found is clickable too
        # A contour proposal supplies geometry only; it is not evidence that a region is actionable.
        clickable = (None if d.label == "proposal" else
                     True if etype in CLICKABLE_TYPES or etype == ElementType.TEXT else None)
        out.append(Candidate(
            box=d.box, type=etype, text=text, det_score=d.score,
            det_source="proposal" if d.label == "proposal" else "detector",
            ocr_score=_mean_score(own) if own else None,
            clickable=clickable,
            parts=[own[k].text for k in reading_order([ln.box for ln in own])] if len(own) > 1 else [],
        ))
    for j, ln in enumerate(lines):
        if j in owner:
            continue
        # A native single-word result is semantically the same OCR text as its line,
        # but may have a materially tighter box.  Keep the line in `ocr_lines` while
        # avoiding a duplicate OCR-only element that could win an exact-text tie.
        native_single_word = (len(ln.words) == 1 and ln.words[0].text == ln.text
                              and ln.words[0].box != ln.box)
        if native_single_word:
            continue
        is_link = bool(_URL.match(ln.text.strip()))
        out.append(Candidate(box=ln.box, type=ElementType.LINK if is_link else ElementType.TEXT,
                             text=ln.text, ocr_score=ln.score, clickable=True if is_link else None))
    # Keep the established line candidates intact, and add exact OCR word boxes as
    # non-clickable text candidates. This lets text grounding use the word geometry
    # without treating OCR alone as proof of an interactive control.
    for ln in lines:
        for word in ln.words:
            # A single-word OCR line already has the same localization and text;
            # emitting it twice creates a false ambiguity at one screen position.
            if len(ln.words) == 1 and word.text == ln.text and word.box == ln.box:
                continue
            out.append(Candidate(box=word.box, type=ElementType.TEXT, text=word.text,
                                 ocr_score=word.score, clickable=None, native_word=True))
    return out



def _uia_role_rank(control_type: str) -> int:
    """Rank native UIA roles by their action semantics, not by their display text.

    A XAML/WinUI control can expose a child Text node with the same label and a
    nearly identical rectangle as its parent Button/MenuItem.  The child must
    never overwrite the parent's actionable role during evidence fusion.
    """
    from .uia import is_interactive_control

    kind = str(control_type or "").strip().lower()
    if is_interactive_control(kind):
        return 3
    if kind == "text":
        return 1
    return 0


def _uia_evidence_rank(*, control_type: str, enabled, offscreen,
                       is_control_element, focusable) -> tuple[int, int, int, int, int]:
    """Deterministic precedence for competing UIA nodes describing one control.

    Role is deliberately the primary key.  An enabled Text child must not replace
    a disabled Button/MenuItem parent and accidentally make it executable.
    """
    return (
        _uia_role_rank(control_type),
        1 if enabled is True else (-1 if enabled is False else 0),
        1 if offscreen is False else (-1 if offscreen is True else 0),
        1 if is_control_element is True else (-1 if is_control_element is False else 0),
        1 if focusable is True else 0,
    )


def _candidate_uia_rank(candidate: Candidate) -> tuple[int, int, int, int, int]:
    return _uia_evidence_rank(
        control_type=candidate.control_type or "",
        enabled=candidate.uia_enabled,
        offscreen=candidate.uia_offscreen,
        is_control_element=candidate.uia_is_control_element,
        focusable=candidate.uia_focusable,
    )


def fuse_uia(candidates: list[Candidate], controls, *, screen, width: int, height: int,
             dpi_scale: float = 1.0) -> list[Candidate]:
    """Fuse read-only UIA controls into the visual candidate set.

    UIA rectangles arrive in virtual-desktop physical pixels; all Candidate boxes are in
    screenshot pixels. Matching requires geometric agreement plus label agreement when both
    sources have text, preventing a large parent pane from absorbing several child controls.

    Crucially, when an actionable UIA Button/MenuItem and its same-label Text child overlap,
    the actionable parent remains the authoritative UIA record regardless of traversal order.
    """
    from .geometry import clip
    from .confidence import normalize
    from .uia import to_element_type, is_interactive_control

    out = list(candidates)
    seen_uia: list[tuple[tuple[float, float, float, float], str, str]] = []

    # UIA traversal is breadth-first, but provider ordering is not guaranteed across Windows
    # builds. Process actionable nodes first; the rank check below also makes merging safe if
    # a provider returns a weaker Text child before its Button/MenuItem parent.
    ordered_controls = sorted(
        list(controls or []),
        key=lambda c: _uia_evidence_rank(
            control_type=str(getattr(c, "control_type", "") or "").lower(),
            enabled=getattr(c, "enabled", None),
            offscreen=getattr(c, "offscreen", None),
            is_control_element=getattr(c, "is_control_element", None),
            focusable=getattr(c, "focusable", None),
        ),
        reverse=True,
    )

    for control in ordered_controls:
        desktop = getattr(control, "bounds_desktop", None)
        if not desktop:
            continue
        box = clip((desktop[0] - screen.left, desktop[1] - screen.top,
                    desktop[2] - screen.left, desktop[3] - screen.top), width, height)
        if box[2] - box[0] < 4 * dpi_scale or box[3] - box[1] < 4 * dpi_scale:
            continue
        name = str(getattr(control, "name", "") or "").strip()[:256]
        ctype = str(getattr(control, "control_type", "") or "").strip().lower()
        if bool(getattr(control, "is_password", False)):
            name = ""
        if not name and not ctype:
            continue

        etype = to_element_type(ctype)
        enabled = getattr(control, "enabled", None)
        offscreen = getattr(control, "offscreen", None)
        if offscreen is True:
            continue
        interactive = is_interactive_control(ctype)
        clickable = True if interactive and enabled is True else (False if not interactive or enabled is False else None)
        score = 0.94 if name and enabled is True else 0.88 if name else 0.72
        if enabled is False:
            score = min(score, 0.65)
        if getattr(control, "focusable", None) is True:
            score = min(0.99, score + 0.02)

        # Exact same-provider duplicates can be dropped. Different UIA roles at the same
        # geometry (e.g. MenuItem parent + Text child) must both be considered for role fusion.
        duplicate = any(iou(box, old_box) >= 0.88 and normalize(name) == normalize(old_name)
                        and ctype == old_type for old_box, old_name, old_type in seen_uia)
        if duplicate:
            continue
        seen_uia.append((box, name, ctype))

        match_idx = None
        best_quality = 0.0
        for index, candidate in enumerate(out):
            overlap = iou(box, candidate.box)
            uia_inside = containment(box, candidate.box)
            visual_inside = containment(candidate.box, box)
            same_label = bool(name and candidate.text and normalize(name) == normalize(candidate.text))
            geometry_match = overlap >= 0.42 or (uia_inside >= 0.92 and visual_inside >= 0.15
                                                  and area(candidate.box) <= 4.0 * area(box))
            if same_label and overlap >= 0.18:
                geometry_match = True
            if not geometry_match:
                continue
            if name and candidate.text and not same_label:
                continue
            quality = overlap + (0.35 if same_label else 0.0)
            if quality > best_quality:
                best_quality, match_idx = quality, index

        metadata = {
            "automation_id": getattr(control, "automation_id", None),
            "control_type": ctype or None,
            "native_hwnd": getattr(control, "native_hwnd", None),
            "native_process_id": getattr(control, "process_id", None),
            "uia_enabled": enabled,
            "uia_offscreen": offscreen,
            "uia_focusable": getattr(control, "focusable", None),
            "uia_has_keyboard_focus": getattr(control, "has_keyboard_focus", None),
            "uia_help_text": getattr(control, "help_text", None),
            "uia_access_key": getattr(control, "access_key", None),
            "uia_item_status": getattr(control, "item_status", None),
            "uia_framework_id": getattr(control, "framework_id", None),
            "uia_is_control_element": getattr(control, "is_control_element", None),
            "uia_is_content_element": getattr(control, "is_content_element", None),
            "uia_runtime_id": getattr(control, "runtime_id", None),
        }
        incoming_rank = _uia_evidence_rank(
            control_type=ctype, enabled=enabled, offscreen=offscreen,
            is_control_element=getattr(control, "is_control_element", None),
            focusable=getattr(control, "focusable", None),
        )

        if match_idx is not None:
            candidate = out[match_idx]
            existing_rank = _candidate_uia_rank(candidate) if candidate.uia_score is not None else (-1, -1, -1, -1, -1)
            existing_role = str(candidate.control_type or "")
            replace_primary = candidate.uia_score is None or incoming_rank > existing_rank
            candidate.uia_score = max(candidate.uia_score or 0.0, score)

            if replace_primary:
                # Replace role/state as one coherent UIA record. Do not keep an actionable
                # ControlType while accidentally carrying the Text child's enabled state.
                for key, value in metadata.items():
                    if value is not None:
                        setattr(candidate, key, value)
                # UIA is the semantic source for UIA-only candidates. Preserve a detector's
                # classification when it independently supplied a visual control box.
                if candidate.det_score is None and _uia_role_rank(ctype) > _uia_role_rank(existing_role):
                    candidate.type = etype
                if enabled is False:
                    candidate.clickable = False
                elif interactive and enabled is True:
                    candidate.clickable = True
                elif candidate.clickable is None:
                    candidate.clickable = clickable
            else:
                # A weaker child may contribute non-authoritative descriptive fields, but it
                # must never overwrite the selected ControlType, enabled state, HWND or PID.
                for key in ("uia_help_text", "uia_access_key", "uia_item_status",
                            "uia_framework_id", "uia_runtime_id"):
                    value = metadata.get(key)
                    if getattr(candidate, key, None) is None and value is not None:
                        setattr(candidate, key, value)
                # Explicitly disabled evidence always fails closed, even if another provider
                # reports a same-label child as enabled.
                if enabled is False and interactive:
                    candidate.clickable = False
                    candidate.uia_enabled = False
            continue

        out.append(Candidate(
            box=box, type=etype, text=name, det_score=None, det_source="uia",
            ocr_score=None, clickable=clickable, uia_score=score,
            **metadata,
        ))
    return out
