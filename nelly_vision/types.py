"""Internal data types and backend interfaces.

Backends (detector, OCR, VLM) are swappable: anything with the methods below works, which is
how the tests run without models and how a fine-tuned YOLO11n replaces the default detector.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from PIL import Image

from contracts.perception import ElementType

from .geometry import Box


@dataclass
class Detection:
    box: Box                 # pixels
    score: float
    label: str = "icon"      # detector class name


@dataclass
class OcrWord:
    """A word localized by the OCR backend (never inferred from its parent line box)."""
    box: Box                 # pixels in the image passed to the OCR engine
    text: str
    score: float | None      # often inherited from the parent recognition result
    parent_line_id: str
    lang: str = "en"
    coordinate_space: Literal["image_pixels"] = "image_pixels"


@dataclass
class OcrLine:
    box: Box                 # pixels
    text: str
    score: float | None      # None: the engine gives no score (unknown, not 0)
    lang: str = "en"
    line_id: str | None = None
    words: list[OcrWord] = field(default_factory=list)
    word_localization: Literal["available", "unavailable"] = "unavailable"
    coordinate_space: Literal["image_pixels"] = "image_pixels"


@dataclass
class Candidate:
    """One element on its way from the fast layer (and maybe the VLM) to a UIElement."""
    box: Box
    type: ElementType
    text: str = ""
    description: str = ""
    det_score: float | None = None      # None: no detector box (OCR-only text)
    det_source: str = "detector"        # "detector" | "proposal" (edge proposals, no learned detector)
    ocr_score: float | None = None      # None: no text read
    clickable: bool | None = None
    source: str = "fast"                # "fast" | "vlm"
    vlm_score: float | None = None      # how much the VLM answer is trusted; None: VLM not asked
    grounded: bool = False              # the VLM pointed at this element for the current target
    ground_method: str | None = None    # "vlm_selection" | "vlm_box_snapped" | "vlm_box_only"
    vlm_confirmed: bool | None = None   # VLM choice independently confirmed (own text matches, or the crop check)
    native_word: bool = False           # exact geometry from the OCR backend, never inferred from a line box
    # UI Automation evidence. Kept distinct from OCR/detector scores for transparent fusion.
    uia_score: float | None = None
    automation_id: str | None = None
    control_type: str | None = None
    native_hwnd: int | None = None
    native_process_id: int | None = None
    uia_enabled: bool | None = None
    uia_offscreen: bool | None = None
    uia_focusable: bool | None = None
    uia_has_keyboard_focus: bool | None = None
    uia_help_text: str | None = None
    uia_access_key: str | None = None
    uia_item_status: str | None = None
    uia_framework_id: str | None = None
    uia_is_control_element: bool | None = None
    uia_is_content_element: bool | None = None
    uia_runtime_id: str | None = None
    signals: dict[str, float] = field(default_factory=dict)   # filled by confidence.py
    confidence: float = 0.0
    parts: list[str] = field(default_factory=list)   # the separate OCR lines joined into `text` (e.g. "Save as", "Ctrl+Shift+S")

    @property
    def label(self) -> str:
        return self.text or self.description

    def relevance(self, target: str) -> float:
        """Best match of the target against the whole text, the description, or one OCR line of the element: a
        menu item reads "Save as" + "Ctrl+Shift+S" as two lines, and "Save as" alone names that element."""
        from .confidence import text_relevance
        return max([text_relevance(target, self.text), text_relevance(target, self.description)]
                   + [text_relevance(target, p) for p in self.parts])


class Detector(Protocol):
    def detect(self, image: Image.Image) -> list[Detection]: ...


class OcrEngine(Protocol):
    def read(self, image: Image.Image) -> list[OcrLine]: ...


class Vlm(Protocol):
    can_ground: bool

    def caption(self, crops: list[Image.Image]) -> list[str]:
        """Short semantic description of each crop (icon, button, field)."""

    def read_text(self, crops: list[Image.Image]) -> list[str]:
        """Text inside each crop; '' when there is none or the model cannot read."""

    def ground(self, image: Image.Image, phrase: str) -> list[Box]:
        """Pixel boxes in `image` matching `phrase`; [] when not found or unsupported."""


class SelectingVlm(Vlm, Protocol):
    """A VLM that can pick the target among numbered candidates (qwen_vlm.QwenVlm). Perception
    prefers this over ground(): the answer is a mark number, checked against our own boxes."""

    def select_target(self, image: Image.Image, target: str, marks: list[tuple[int, Box, str]],
                      context: str = ""): ...   # -> qwen_vlm.VlmSelection
