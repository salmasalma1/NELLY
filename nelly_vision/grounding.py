"""Deterministic Grounding Resolver for the Hybrid Perception pipeline.

The resolver combines UIA identity, detector localization, OCR text, optional VLM selection,
window scope, actionability and ambiguity. It never turns a coordinate into input; that remains
the CoordinateManager/Executor boundary.
"""
from __future__ import annotations

from contracts.perception import GroundingResult
from .confidence import collapse_target_aliases
from .geometry import iou


class GroundingResolver:
    def __init__(self, config):
        self.cfg = config

    def resolve(self, *, target, screenshot_id, candidates, elements, gate):
        good = [m for m in gate.matches if m.relevance >= self.cfg.relevance_threshold]
        if not good:
            return GroundingResult(target=target, screenshot_id=screenshot_id, status="not_found",
                                   confidence=0.0, method="none",
                                   reason="; ".join(gate.reasons) or "no element matches the target")

        # Collapse OCR/UIA/detector aliases using the same policy as the confidence gate.
        # This includes nested UIA Button/Text boxes with the same label, not only high-IoU boxes.
        distinct = collapse_target_aliases(candidates, good)
        best = distinct[0]
        candidate = candidates[best.index]
        element = elements[best.index]
        confidence = min(1.0, max(0.0, float(candidate.confidence)))
        alternatives = [elements[m.index].id for m in distinct[1:4]]

        # The original confidence gate may have called overlapping provider aliases
        # "ambiguous". If they collapse to one physical control and that was the ONLY
        # reason for VLM, clear that stale ambiguity. Other reasons (low confidence,
        # poor screen quality, etc.) remain fail-closed.
        alias_ambiguity_only = (
            gate.use_vlm and len(distinct) == 1 and bool(gate.reasons)
            and all(str(reason).lower().startswith("ambiguous:") for reason in gate.reasons)
        )
        effective_use_vlm = gate.use_vlm and not alias_ambiguity_only

        # Different, spatially separated controls with near-equal relevance must never be
        # converted to a pointer target without another observation or user clarification.
        rivals = [m for m in distinct[1:]
                  if best.rank - m.rank <= self.cfg.ambiguity_margin
                  and iou(candidate.box, candidates[m.index].box) < 0.3]
        if rivals:
            return GroundingResult(target=target, screenshot_id=screenshot_id, status="ambiguous",
                                   element_id=element.id, bbox_norm=element.bbox_norm,
                                   confidence=min(confidence, 0.5), method="text_match",
                                   reason=f"{1 + len(rivals)} separate controls match {target!r} with similar relevance",
                                   alternatives=[elements[m.index].id for m in rivals[:3]])

        if candidate.clickable is False or candidate.uia_enabled is False:
            return GroundingResult(target=target, screenshot_id=screenshot_id, status="rejected",
                                   element_id=element.id, bbox_norm=element.bbox_norm,
                                   confidence=confidence, method="none",
                                   reason="the matched UI control is explicitly disabled or non-actionable",
                                   alternatives=alternatives)
        if candidate.uia_score is not None:
            from .uia import is_interactive_control
            native_actionable_role = is_interactive_control(candidate.control_type or "")
            visual_actionable_evidence = (
                candidate.det_score is not None
                and candidate.clickable is True
                and candidate.type.value in {"button", "menu_item", "link", "input", "checkbox", "tab"}
            )
            if not native_actionable_role and not visual_actionable_evidence:
                return GroundingResult(
                    target=target, screenshot_id=screenshot_id, status="rejected",
                    element_id=element.id, bbox_norm=element.bbox_norm,
                    confidence=confidence, method="none",
                    reason=("UIA matched a non-interactive Text/other node; no independent "
                            "interactive detector evidence is available"),
                    alternatives=alternatives,
                )
        if candidate.clickable is not True:
            return GroundingResult(target=target, screenshot_id=screenshot_id, status="ambiguous",
                                   element_id=element.id, bbox_norm=element.bbox_norm,
                                   confidence=min(confidence, 0.5), method="uia_match",
                                   reason="perception found the label but did not establish that this element is actionable; pointer execution is blocked",
                                   alternatives=alternatives)

        # A unique, enabled, visible native UIA control is the strongest semantic source.
        from .uia import is_interactive_control
        if (candidate.uia_score is not None and candidate.uia_enabled is True
                and candidate.uia_offscreen is not True and candidate.clickable is True
                and is_interactive_control(candidate.control_type or "")
                and best.relevance >= max(self.cfg.relevance_threshold, self.cfg.uia_fast_path_relevance)
                and confidence >= self.cfg.uia_fast_path_confidence and not effective_use_vlm):
            return GroundingResult(target=target, screenshot_id=screenshot_id, status="grounded",
                                   element_id=element.id, bbox_norm=element.bbox_norm,
                                   confidence=round(confidence, 4), method="uia_match",
                                   reason="unique enabled UI Automation control matched the target",
                                   alternatives=alternatives)

        independent = sum((candidate.det_score is not None, candidate.ocr_score is not None,
                           candidate.uia_score is not None))
        method = "fusion_match" if independent >= 2 else "text_match"
        weak = confidence < self.cfg.gate_threshold
        vlm_unconfirmed = (candidate.ground_method in {"vlm_selection", "vlm_box_snapped"}
                           and candidate.vlm_confirmed is not True)
        if effective_use_vlm or weak or candidate.ground_method == "vlm_box_only" or vlm_unconfirmed:
            reason = "; ".join(gate.reasons)
            if not reason:
                reason = ("VLM-only geometry is not independently confirmed" if candidate.ground_method == "vlm_box_only"
                          else "VLM target choice is not independently confirmed" if vlm_unconfirmed
                          else f"element confidence {confidence:.2f} is below {self.cfg.gate_threshold:.2f}")
            return GroundingResult(target=target, screenshot_id=screenshot_id, status="ambiguous",
                                   element_id=element.id, bbox_norm=element.bbox_norm,
                                   confidence=round(confidence, 4),
                                   method=candidate.ground_method or method, reason=reason,
                                   alternatives=alternatives)

        return GroundingResult(target=target, screenshot_id=screenshot_id, status="grounded",
                               element_id=element.id, bbox_norm=element.bbox_norm,
                               confidence=round(confidence, 4), method=method,
                               reason=f"{method}: relevance {best.relevance:.2f}, confidence {confidence:.2f}",
                               alternatives=alternatives)
