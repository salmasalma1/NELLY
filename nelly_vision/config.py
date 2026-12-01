"""All tunable numbers of the vision system in one place.

Thresholds are tuned on the validation split only and frozen on 11 Dec (timetable P5).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Model caches stay outside OneDrive; the project detector checkpoints live under models/.
MODELS_DIR = Path(os.getenv("NELLY_MODELS_DIR", Path.home() / ".cache" / "nelly"))
PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class VisionConfig:
    device: str = "auto"  # "auto" | "cuda" | "cpu"

    # --- fast layer: detector
    # OmniParser V3 is the primary detector. The legacy NELLY YOLO remains available only
    # as an explicit fallback via NELLY_DETECTOR_BACKEND=yolo.
    detector_backend: str = field(default_factory=lambda: os.getenv("NELLY_DETECTOR_BACKEND", "omniparser_v3").strip().lower())
    detector_weights: Path | None = field(default_factory=lambda: Path(
        os.getenv("NELLY_DETECTOR_WEIGHTS", PROJECT_ROOT / "models" / "nelly_ui_v2_pilot" / "best.pt")))
    omniparser_v3_weights: Path = field(default_factory=lambda: Path(os.getenv(
        "NELLY_OMNIPARSER_V3_WEIGHTS", PROJECT_ROOT / "models" / "omniparser_v3" / "best.pt")))
    omniparser_imgsz: int = 1280
    omniparser_conf: float = 0.05
    omniparser_iou: float = 0.45
    use_edge_proposals: bool = True   # without a YOLO: icon-sized edge boxes as Set-of-Mark candidates for Qwen
    proposal_min_px: int = 14         # at 100 % scaling
    proposal_max_px: int = 72
    proposal_max: int = 400
    proposal_score: float = 0.15      # below salient_det: weak guesses, never counted as confident evidence

    # --- native Windows UI Automation (read-only perception layer)
    uia_enabled: bool = field(default_factory=lambda: os.getenv("NELLY_UIA_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"})
    uia_max_nodes: int = field(default_factory=lambda: int(os.getenv("NELLY_UIA_MAX_NODES", "450")))
    uia_max_depth: int = field(default_factory=lambda: int(os.getenv("NELLY_UIA_MAX_DEPTH", "9")))
    uia_search_timeout_s: float = field(default_factory=lambda: float(os.getenv("NELLY_UIA_TIMEOUT", "2.0")))
    uia_fast_path: bool = field(default_factory=lambda: os.getenv("NELLY_UIA_FAST_PATH", "1").strip().lower() not in {"0", "false", "off", "no"})
    uia_fast_path_confidence: float = 0.86
    uia_fast_path_relevance: float = 0.88
    uia_merge_iou: float = 0.42
    # Legacy NELLY YOLO inference settings (used only when detector_backend="yolo").
    detector_imgsz: int = field(default_factory=lambda: int(os.getenv("NELLY_DETECTOR_IMGSZ", "1280")))
    detector_conf: float = 0.05     # low on purpose; fusion + scoring prune weak boxes
    detector_iou: float = 0.7

    # --- fast layer: OCR (PaddleOCR 3.x)
    # add "ar" for Arabic screens (second recogniser, ~2x OCR time); env NELLY_OCR_LANGS="en,ar"
    ocr_langs: tuple[str, ...] = field(default_factory=lambda: tuple(
        lang.strip() for lang in os.getenv("NELLY_OCR_LANGS", "en").split(",") if lang.strip()
    ) or ("en",))
    ocr_min_score: float = 0.5
    ocr_det_model: str = "PP-OCRv6_small_det"
    ocr_rec_models: dict[str, str] = field(default_factory=lambda: {
        "en": "PP-OCRv6_small_rec", "ar": "arabic_PP-OCRv5_mobile_rec"})

    # --- fusion
    text_in_box: float = 0.6        # share of an OCR box inside a detection to give it that text
    container_lines: int = 3        # a detection holding this many OCR lines is a panel, not a control
    dedup_iou: float = 0.8

    # --- confidence (rule-based, see confidence.py)
    det_floor: float = 0.05         # detector score mapped to 0
    det_good: float = 0.55          # detector score mapped to 1
    gate_threshold: float = 0.75    # element confidence needed for the fast path
    screen_threshold: float = 0.65  # screen confidence needed when no target is given
    salient_det: float = 0.2        # detector-only boxes below this are weak guesses (kept, not counted)
    min_text_lines: int = 10        # a normal UI screen shows at least this many text lines
    relevance_threshold: float = 0.75  # text match needed to call an element "the target"
    ambiguity_margin: float = 0.05  # two targets closer than this in score = ambiguous
    min_box_px: int = 6

    # --- VLM fallback (runs only when the gate says so)
    vlm_enabled: bool = True
    vlm_backend: str = "qwen"       # the only backend: Qwen VL via an OpenAI-compatible API (Florence-2 was removed)
    vlm_max_crops: int = 24         # icons captioned / texts re-read per fallback call
    vlm_crop_pad: float = 0.15      # context around a crop, share of the box size
    vlm_max_candidates: int = 150   # numbered candidates shown to the VLM for target selection
    vlm_mark_dedup_iou: float = 0.5 # overlapping candidates get one mark (the more confident / labelled one)
    vlm_max_listed_labels: int = 40 # texts listed in the prompt (most target-relevant); all marks are still drawn.
                                    # The listing, not the image, dominates the token cost (~2.5k vs ~1k per call)
    vlm_draw_marks: bool = True     # Set-of-Mark: draw the numbers on the image
    vlm_agree_dist: float = 0.08    # VLM box and chosen mark agree when centres are this close (share of ROI diagonal)
    vlm_snap_iou: float = 0.3       # a VLM box "is" a detector / OCR element above this IoU
    vlm_box_confidence: float = 0.7        # trust in a VLM caption / reading
    vlm_confirmed_confidence: float = 0.85  # VLM choice confirmed by a detector / OCR box (cap)
    vlm_alone_confidence: float = 0.5       # VLM box with no detector / OCR box (stays below the gate)
    vlm_verify_selection: bool = True       # a choice whose own text does not match the target needs a crop check
    vlm_verify_min_confidence: float = 0.6  # the crop check must say "match" with at least this confidence
    # A cloud VLM sees the screenshot. Skip it when the OCR text shows one of these (the caller can
    # also pass allow_vlm=False); a local server (localhost) is not affected.
    vlm_remote_block_keywords: tuple[str, ...] = (
        "password", "passcode", "cvv", "card number", "iban", "one-time code", "otp",
        "كلمة المرور", "كلمة السر", "رقم البطاقة", "رمز التحقق")

    # Qwen (vision-capable) via an OpenAI-compatible endpoint. Defaults: Groq cloud; for a local
    # model point qwen_base_url at Ollama / vLLM (e.g. http://localhost:11434/v1, model "qwen2.5vl:3b",
    # qwen_box_format "pixels", qwen_api_key_env "").
    qwen_base_url: str = field(default_factory=lambda: os.getenv("NELLY_QWEN_BASE_URL", "https://api.groq.com/openai/v1"))
    qwen_model: str = field(default_factory=lambda: os.getenv("NELLY_QWEN_MODEL", "qwen/qwen3.8-27b"))
    qwen_api_key_env: str = "GROQ_API_KEY"   # name of the env variable holding the key (never the key itself)
    qwen_box_format: str = "qwen_1000"       # "qwen_1000" (Qwen3-VL) | "pixels" (Qwen2.5-VL) | "unit"
    qwen_reasoning_effort: str | None = "none"  # Groq Qwen3: no thinking tokens -> ~1 s answers
    qwen_timeout_s: float = field(default_factory=lambda: float(os.getenv("NELLY_QWEN_TIMEOUT", "30")))  # local: raise
    qwen_max_retries: int = 2
    qwen_max_wait_s: float = 10.0            # longest rate-limit wait accepted before giving up
    qwen_max_image_side: int = 1280          # captions / reading
    qwen_select_image_side: int = 1920       # target selection: marks must stay legible
    qwen_jpeg_quality: int = 85

    # --- verification
    settle_s: float = 0.5           # wait before the post-action screenshot
    retry_settle_s: float = 1.0     # extra wait before re-perception
    pixel_change: float = 0.0005    # share of changed pixels that counts as "changed" (0.05 %)

    def resolved_device(self) -> str:
        if self.device != "auto":
            return self.device
        try:
            import torch
            return "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            return "cpu"
