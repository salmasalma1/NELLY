"""NELLY shared contracts - perception (owned by the vision package: OS control and perception).

Coordinate frames (never mixed implicitly):
- bbox_norm / point_norm: [x1, y1, x2, y2] / (x, y) floats in 0-1 relative to the captured
  screenshot (frame "screenshot"). x grows right, y grows down.
- screenshot pixels: the same, times ScreenInfo.w / ScreenInfo.h.
- virtual-desktop physical pixels: screenshot pixels + (ScreenInfo.left, ScreenInfo.top), the
  screenshot's origin on the Windows virtual desktop. Can be negative (monitor left of / above
  the primary). This is the only frame the executor receives.
Window bounds (WindowInfo.bounds) are always virtual-desktop physical pixels.
The process is per-monitor DPI aware (capture.set_dpi_awareness), so capture, window rects and
mouse input all use physical pixels and no DPI factor is ever applied on top.
nelly_vision.coordinates is the one place that converts between these frames.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "0.4"
SUPPORTED_VERSIONS = ("0.2", "0.3", "0.4")   # additive UIA + Win32 provenance fields
SchemaVersion = Literal["0.2", "0.3", "0.4"]
BBoxNorm = tuple[float, float, float, float]
Provenance = Literal["win32", "uia", "detector", "proposal", "ocr", "vlm"]   # proposal: edge proposals, no learned detector


class OcrWordObservation(BaseModel):
    """A true OCR-provided word region in normalized screenshot coordinates."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(min_length=1)
    bbox_norm: BBoxNorm
    confidence: float | None = Field(None, ge=0.0, le=1.0)
    parent_line_id: str
    lang: str = "en"
    coordinate_space: Literal["screenshot_norm"] = "screenshot_norm"

    @field_validator("bbox_norm")
    @classmethod
    def _check_bbox(cls, v):
        return check_bbox_norm(v)


class OcrLineObservation(BaseModel):
    """Backward-compatible OCR line plus optional native word localization."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(min_length=1)
    bbox_norm: BBoxNorm
    confidence: float | None = Field(None, ge=0.0, le=1.0)
    line_id: str
    lang: str = "en"
    words: list[OcrWordObservation] = Field(default_factory=list)
    word_localization: Literal["available", "unavailable"] = "unavailable"
    coordinate_space: Literal["screenshot_norm"] = "screenshot_norm"

    @field_validator("bbox_norm")
    @classmethod
    def _check_bbox(cls, v):
        return check_bbox_norm(v)

    @model_validator(mode="after")
    def _word_state_matches(self):
        if self.word_localization == "available" and not self.words:
            raise ValueError("available word localization needs at least one word")
        if self.word_localization == "unavailable" and self.words:
            raise ValueError("unavailable word localization cannot contain word boxes")
        return self


def check_bbox_norm(v: BBoxNorm) -> BBoxNorm:
    x1, y1, x2, y2 = v
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):   # NaN fails every comparison
        raise ValueError(f"bbox_norm must satisfy 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1, got {v}")
    return v


class ElementType(str, Enum):
    TEXT = "text"
    ICON = "icon"
    BUTTON = "button"
    INPUT = "input"
    CHECKBOX = "checkbox"
    LINK = "link"
    MENU_ITEM = "menu_item"
    TAB = "tab"
    IMAGE = "image"
    OTHER = "other"


class UIElement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^e\d+$", description="Visible number in reading order: 'e1', 'e2', ...")
    type: ElementType
    text: str = Field("", description="Visible text (OCR), or the VLM's reading when OCR failed")
    description: str = Field("", description="Semantic description from the VLM, e.g. 'settings gear icon'")
    bbox_norm: BBoxNorm = Field(description="[x1, y1, x2, y2] in 0-1 of the screenshot")
    confidence: float = Field(ge=0.0, le=1.0, description="Rule-based element confidence")
    source: Literal["fast", "vlm"] = "fast"
    clickable: bool | None = Field(None, description="True / False when known, None when unsure")
    # --- 0.3
    provenance: tuple[Provenance, ...] = Field((), description="Which components produced this element")
    det_confidence: float | None = Field(None, ge=0.0, le=1.0, description="Raw detector score; None: no box")
    ocr_confidence: float | None = Field(None, ge=0.0, le=1.0, description="OCR score; None: unknown, not 0")
    stable_id: str | None = Field(None, description="Hash of type + coarse box + text, stable across frames")
    # --- 0.4 UI Automation identity/evidence. These are metadata only; they do not execute controls.
    automation_id: str | None = Field(None, description="Native UIA AutomationId, if exposed by the app")
    control_type: str | None = Field(None, description="Native UIA ControlType name, if available")
    native_hwnd: int | None = Field(None, gt=0, description="HWND associated with this UIA element, if any")
    native_process_id: int | None = Field(None, gt=0, description="Process id reported by the UIA provider")
    uia_enabled: bool | None = Field(None, description="UIA IsEnabled state; None means unknown")
    uia_offscreen: bool | None = Field(None, description="UIA IsOffscreen state; None means unknown")
    uia_focusable: bool | None = Field(None, description="UIA IsKeyboardFocusable state; None means unknown")
    uia_has_keyboard_focus: bool | None = Field(None, description="UIA HasKeyboardFocus state; None means unknown")
    uia_help_text: str | None = Field(None, description="UIA HelpText, if exposed by the provider")
    uia_access_key: str | None = Field(None, description="UIA AccessKey, if exposed by the provider")
    uia_item_status: str | None = Field(None, description="UIA ItemStatus, if exposed by the provider")
    uia_framework_id: str | None = Field(None, description="UI framework identifier reported by UIA")
    uia_is_control_element: bool | None = Field(None, description="UIA IsControlElement state")
    uia_is_content_element: bool | None = Field(None, description="UIA IsContentElement state")

    @field_validator("bbox_norm")
    @classmethod
    def _check_bbox(cls, v):
        return check_bbox_norm(v)

    @property
    def center_norm(self) -> tuple[float, float]:
        x1, y1, x2, y2 = self.bbox_norm
        return (x1 + x2) / 2, (y1 + y2) / 2

    @property
    def label(self) -> str:
        """Text if any, else the VLM description."""
        return self.text or self.description


class ScreenInfo(BaseModel):
    """The captured image's reference frame."""
    model_config = ConfigDict(extra="forbid")

    w: int = Field(gt=0, description="Screenshot width in physical pixels")
    h: int = Field(gt=0, description="Screenshot height in physical pixels")
    dpi_scale: float = Field(gt=0, description="Monitor scaling, 1.0 = 96 DPI (100 %), 1.5 = 150 %. "
                                               "Informational: coordinates are already physical")
    left: int = Field(0, description="Screenshot origin on the virtual desktop, physical px (may be < 0)")
    top: int = 0
    # --- 0.3
    frame: Literal["monitor", "window", "region", "virtual_desktop"] = Field(
        "monitor", description="What was captured; a window or region capture keeps its crop origin in left/top")
    pixel_space: Literal["physical"] = "physical"
    monitor_index: int | None = Field(None, description="Index in coordinates.get_monitor_metadata()")
    captured_at: datetime | None = Field(None, description="UTC time pixels were captured; absent for offline images")

    @field_validator("captured_at")
    @classmethod
    def _utc_capture_time(cls, v):
        if v is not None and v.tzinfo is None:
            raise ValueError("captured_at must be timezone-aware")
        return v.astimezone(timezone.utc) if v is not None else None


class WindowInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hwnd: int | None = None
    title: str = ""
    process: str = ""
    bounds: tuple[int, int, int, int] | None = Field(
        None, description="left, top, right, bottom in virtual-desktop physical pixels (visible frame)")
    # --- 0.3
    dpi_scale: float | None = Field(None, gt=0, description="Scaling of the monitor holding the window")
    minimized: bool = False
    # --- 0.4 richer Win32 application/window state. All handles/ids are optional for old/offline payloads.
    pid: int | None = Field(None, gt=0)
    thread_id: int | None = Field(None, gt=0)
    parent_hwnd: int | None = Field(None, gt=0)
    root_hwnd: int | None = Field(None, gt=0)
    root_owner_hwnd: int | None = Field(None, gt=0)
    owner_hwnd: int | None = Field(None, gt=0)
    root_owner_pid: int | None = Field(None, gt=0)
    class_name: str = ""
    visible: bool | None = None
    enabled: bool | None = None
    foreground: bool | None = None
    # Win32 input/focus state and the top-level HWNDs in the same root-owner family.
    foreground_hwnd: int | None = Field(None, gt=0)
    active_hwnd: int | None = Field(None, gt=0)
    focused_hwnd: int | None = Field(None, gt=0)
    focused_pid: int | None = Field(None, gt=0)
    related_hwnds: tuple[int, ...] = Field((), description="Visible top-level windows sharing this application's GA_ROOTOWNER")

    @field_validator("bounds")
    @classmethod
    def _check_bounds(cls, v):
        if v is not None and not (v[0] < v[2] and v[1] < v[3]):
            raise ValueError(f"window bounds must satisfy left < right and top < bottom, got {v}")
        return v


class PerceptionMeta(BaseModel):
    """How an observation was produced and why the VLM ran (or not)."""
    model_config = ConfigDict(extra="forbid")

    method: Literal["fast", "hybrid"] = "fast"
    detector: str | None = Field(None, description="Primary detector backend: OmniParser V3, legacy YOLO, edge proposals, or none")
    fallback_triggered: bool = False
    fallback_reasons: list[str] = Field(default_factory=list)
    vlm_backend: str | None = None
    vlm_model: str | None = None
    vlm_error: str | None = Field(None, description="Fallback wanted but failed; the fast result was kept")
    target: str | None = None
    # --- 0.4 layered-perception diagnostics, suitable for traces and offline analysis.
    layers_attempted: list[str] = Field(default_factory=list)
    layers_succeeded: list[str] = Field(default_factory=list)
    uia_status: Literal["not_attempted", "available", "empty", "unavailable", "error"] = "not_attempted"
    uia_error: str | None = None
    uia_element_count: int = Field(0, ge=0)
    win32_state_status: Literal["available", "partial", "unavailable", "offline"] = "unavailable"
    ocr_backend: str | None = Field(None, description="OCR backend name; no model is started on a UIA fast-path")
    layer_errors: dict[str, str] = Field(default_factory=dict, description="Per-layer errors; one failed layer must not hide other evidence")
    grounding_status: Literal["grounded", "ambiguous", "not_found", "rejected"] | None = None
    grounding_method: str | None = None
    grounding_element_id: str | None = None


class ScreenObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = SCHEMA_VERSION
    screenshot_id: str = Field(min_length=1, description="Observation id (one screenshot, one observation)")
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: Literal["live_capture", "offline_image"] = "offline_image"
    elements: list[UIElement] = Field(default_factory=list)
    ocr_lines: list[OcrLineObservation] = Field(default_factory=list,
                                                description="OCR lines and native word boxes, normalized to screenshot")
    ocr_text: str = ""
    screen: ScreenInfo
    window: WindowInfo | None = None
    confidence: float = Field(1.0, ge=0.0, le=1.0, description="Overall perception confidence")
    vlm_used: bool = False
    timings_ms: dict[str, float] = Field(default_factory=dict)
    # --- 0.3
    bbox_frame: Literal["screenshot"] = "screenshot"
    perception: PerceptionMeta = Field(default_factory=PerceptionMeta)
    warnings: list[str] = Field(default_factory=list)

    @field_validator("captured_at")
    @classmethod
    def _utc_observation_time(cls, v):
        if v.tzinfo is None:
            raise ValueError("captured_at must be timezone-aware")
        return v.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [e.id for e in self.elements]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate element ids")
        return self

    @property
    def observation_id(self) -> str:
        return self.screenshot_id

    def element(self, element_id: str) -> UIElement | None:
        return next((e for e in self.elements if e.id == element_id), None)

    def to_screen_px(self, x_norm: float, y_norm: float) -> tuple[int, int]:
        """Normalised point -> absolute physical pixel on the virtual desktop.
        Kept for 0.2 callers; the executor should use coordinates.resolve_target_point(), which
        also checks staleness, window movement and bounds."""
        import warnings
        warnings.warn("ScreenObservation.to_screen_px() skips the coordinate checks; use "
                      "nelly_vision.coordinates.CoordinateManager.resolve_target_point()", DeprecationWarning, stacklevel=2)
        return (self.screen.left + round(x_norm * self.screen.w),
                self.screen.top + round(y_norm * self.screen.h))

    def to_prompt(self, max_elements: int = 150) -> str:
        """Token-lean element table for LLM prompts: id type 'label' [x1,y1,x2,y2] (~20 tokens a line).

        Over max_elements, keeps the most confident elements and prints them in reading order.
        """
        keep = self.elements
        if len(keep) > max_elements:
            chosen = {e.id for e in sorted(keep, key=lambda e: -e.confidence)[:max_elements]}
            keep = [e for e in self.elements if e.id in chosen]
        lines = []
        for e in keep:
            x1, y1, x2, y2 = e.bbox_norm
            lines.append(f"{e.id} {e.type.value} {e.label[:40]!r} [{x1:.2f},{y1:.2f},{x2:.2f},{y2:.2f}]")
        if len(keep) < len(self.elements):
            lines.append(f"({len(self.elements) - len(keep)} low-confidence elements omitted)")
        return "\n".join(lines)


class GroundingResult(BaseModel):
    """Where the intended target is, in the screenshot frame. Built only from validated
    detector / OCR / VLM evidence (never raw model output)."""
    model_config = ConfigDict(extra="forbid")

    schema_version: SchemaVersion = SCHEMA_VERSION
    target: str = Field(min_length=1)
    screenshot_id: str = Field(min_length=1)
    status: Literal["grounded", "ambiguous", "not_found", "rejected"]
    element_id: str | None = Field(None, pattern=r"^e\d+$")
    bbox_norm: BBoxNorm | None = None
    frame: Literal["screenshot"] = "screenshot"
    confidence: float = Field(ge=0.0, le=1.0)
    method: Literal["text_match", "uia_match", "fusion_match", "vlm_selection", "vlm_box_snapped", "vlm_box_only", "none"] = "none"
    reason: str = ""
    alternatives: list[str] = Field(default_factory=list, description="Other element ids that also match")

    @field_validator("bbox_norm")
    @classmethod
    def _check_bbox(cls, v):
        return None if v is None else check_bbox_norm(v)

    @model_validator(mode="after")
    def _consistent(self):
        if self.status == "grounded" and (self.element_id is None or self.bbox_norm is None):
            raise ValueError("a grounded result needs element_id and bbox_norm")
        if self.status == "grounded" and self.method == "vlm_box_only":
            raise ValueError("a VLM box that no detector / OCR element confirms cannot count as grounded")
        if self.status == "not_found" and self.element_id is not None:
            raise ValueError("not_found cannot name an element")
        return self
