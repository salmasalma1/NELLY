"""UI-element detectors for the fast layer.

YoloDetector     a NELLY-trained Ultralytics YOLO checkpoint (tools/train_ui_yolo.py).
OmniParserV3Detector the separate MIT-licensed OmniParser V3 TorchScript interactable-region model.
EdgeProposer     no learned weights: classical edge / contour box proposals for icon-like regions.
                 Used when no NELLY YOLO checkpoint exists yet, so Qwen still has numbered candidates
                 to choose from (Set-of-Mark). Its boxes are weak guesses (score below salient_det):
                 they never make the screen look confident and never ground a target on their own.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np
from PIL import Image

from .config import VisionConfig
from .geometry import area, containment, iou
from .types import Detection

# SHA-1 of known OmniParser detector checkpoints (v2.0 icon_detect/model.pt)
OMNIPARSER_SHA1 = {"8fd09a28deac79718e8889704611bfdcf2a7a943"}
OMNIPARSER_MARKERS = ("som_office", "omniparser", "orca/popular")


def torch_threads() -> int:
    """CPU threads for the detector. NELLY_TORCH_THREADS, else the physical cores (logical / 2, at least 1).

    Why it is set before every detection: loading PaddleOCR in the same process sets OMP_NUM_THREADS=1, and
    PyTorch then runs the detector on ONE thread (measured 6.2 s -> 13.3 s per look on a 6-core CPU)."""
    try:
        value = int(os.getenv("NELLY_TORCH_THREADS", "0"))
    except ValueError:
        value = 0
    return value if value > 0 else max(1, (os.cpu_count() or 2) // 2)


def ensure_torch_threads(torch) -> int:
    """Put PyTorch back to torch_threads() when something (PaddleOCR) lowered it. Returns the thread count."""
    want = torch_threads()
    try:
        if torch.get_num_threads() != want:
            torch.set_num_threads(want)
    except Exception:                                                   # noqa: BLE001  (never stop a look)
        pass
    return want


class OmniParserWeightsRefused(ValueError):
    """The configured detector checkpoint is an OmniParser model."""


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_not_omniparser(path: Path, train_args: dict | None = None) -> None:
    """Raise if `path` is an OmniParser checkpoint: by hash, by the training-data path stored in the
    checkpoint, or by an OmniParser train_args.yaml next to it."""
    reason = None
    if _sha1(path) in OMNIPARSER_SHA1:
        reason = "known OmniParser checkpoint hash"
    data = str((train_args or {}).get("data", "")).lower()
    if reason is None and any(m in data for m in OMNIPARSER_MARKERS):
        reason = f"trained on OmniParser data ({data})"
    side = path.parent / "train_args.yaml"
    if reason is None and side.exists():
        text = side.read_text(encoding="utf-8", errors="ignore").lower()
        if any(m in text for m in OMNIPARSER_MARKERS):
            reason = "OmniParser train_args.yaml next to the weights"
    if reason:
        raise OmniParserWeightsRefused(
            f"{path}: {reason}. This is an OmniParser checkpoint, not an Ultralytics YOLO checkpoint. "
            "Use NELLY_DETECTOR_BACKEND=omniparser_v3 so it is loaded by OmniParserV3Detector.")


class YoloDetector:
    def __init__(self, config: VisionConfig, weights: str | Path | None = None):
        self.cfg = config
        self.weights = Path(weights or config.detector_weights) if (weights or config.detector_weights) else None
        if self.weights is None or not self.weights.exists():
            raise FileNotFoundError(
                f"NELLY detector weights not found: {self.weights}. Train one (tools/train_ui_yolo.py) and set "
                "NELLY_DETECTOR_WEIGHTS; until then perception runs without a learned detector.")
        check_not_omniparser(self.weights)            # before the model is built
        from ultralytics import YOLO

        self.model = YOLO(str(self.weights))
        check_not_omniparser(self.weights, getattr(self.model, "ckpt", {}).get("train_args") or {})
        self.device = config.resolved_device()
        self.names: dict[int, str] = dict(self.model.names)
        self.name = f"yolo:{self.weights.name}"

    def detect(self, image: Image.Image) -> list[Detection]:
        r = self.model.predict(image, conf=self.cfg.detector_conf, iou=self.cfg.detector_iou,
                               imgsz=self.cfg.detector_imgsz, device=self.device, verbose=False)[0]
        boxes = r.boxes.xyxy.cpu().numpy()
        scores = r.boxes.conf.cpu().numpy()
        classes = r.boxes.cls.cpu().numpy().astype(int)
        return [Detection(box=tuple(float(v) for v in b), score=float(s), label=self.names.get(c, "icon"))
                for b, s, c in zip(boxes, scores, classes)]


class OmniParserV3Detector:
    """OmniParser V3 single-class interactable-region detector.

    The official V3 checkpoint is a self-contained TorchScript module, not an Ultralytics
    checkpoint. It emits (cls_logits, box_ltrb) pairs at strides 8, 16 and 32. We convert
    those regions into NELLY's generic Detection interface; OCR/fusion supplies text and
    NELLY's existing Qwen fallback supplies icon semantics when needed.

    The ZIP containing the TorchScript archive can be passed directly as weights; torch.jit.load
    accepts the archive produced by the official model distribution.
    """

    name = "omniparser_v3"
    STRIDES = (8, 16, 32)

    def __init__(self, config: VisionConfig, weights: str | Path | None = None):
        self.cfg = config
        self.weights = Path(weights or config.omniparser_v3_weights).expanduser()
        if not self.weights.is_file():
            raise FileNotFoundError(f"OmniParser V3 TorchScript weights not found: {self.weights}")
        import torch

        self.torch = torch
        self.device = torch.device(config.resolved_device())
        if self.device.type == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("NELLY_DETECTOR_BACKEND=omniparser_v3 requested CUDA, but CUDA is unavailable")
        try:
            self.model = torch.jit.load(str(self.weights), map_location="cpu").eval().to(self.device)
        except Exception as exc:
            raise RuntimeError(
                f"Could not load OmniParser V3 TorchScript model from {self.weights}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

        # Load NMS lazily so importing NELLY's vision package stays lightweight.
        try:
            from torchvision.ops import nms
        except Exception as exc:
            raise RuntimeError(
                "OmniParser V3 requires a working torchvision.ops.nms in the main Python environment"
            ) from exc
        self._nms = nms

    def _prepare(self, image: Image.Image):
        torch = self.torch
        image = image.convert("RGB")
        width, height = image.size
        imgsz = int(self.cfg.omniparser_imgsz)
        if width <= 0 or height <= 0 or imgsz <= 0:
            raise ValueError(f"Invalid image/model dimensions: image={image.size}, imgsz={imgsz}")
        scale = min(imgsz / width, imgsz / height)
        resized = image.resize(
            (round(width * scale), round(height * scale)), Image.Resampling.BILINEAR
        )
        # OmniParser's official preprocessing anchors padding at the top-left, so inverse
        # coordinate mapping is a single division by scale (no pad offset subtraction).
        canvas = Image.new("RGB", (imgsz, imgsz), (114, 114, 114))
        canvas.paste(resized, (0, 0))
        array = np.asarray(canvas).copy()
        tensor = torch.from_numpy(array).permute(2, 0, 1).float().unsqueeze(0).div_(255.0)
        return tensor.to(self.device), scale, width, height

    def detect(self, image: Image.Image) -> list[Detection]:
        torch = self.torch
        if self.device.type == "cpu":
            ensure_torch_threads(torch)
        tensor, scale, width, height = self._prepare(image)
        with torch.inference_mode():
            outputs = self.model(tensor)
        if not isinstance(outputs, (tuple, list)) or len(outputs) != 6:
            raise RuntimeError(
                "Unexpected OmniParser V3 output: expected six tensors "
                "(cls_logits, box_ltrb) at strides 8/16/32"
            )

        boxes_by_scale, scores_by_scale = [], []
        for i, stride in enumerate(self.STRIDES):
            cls_logits, box_ltrb = outputs[2 * i], outputs[2 * i + 1]
            if cls_logits.ndim != 4 or cls_logits.shape[0] != 1 or cls_logits.shape[1] != 1:
                raise RuntimeError(f"Unexpected class-head shape at stride {stride}: {tuple(cls_logits.shape)}")
            if box_ltrb.ndim != 4 or box_ltrb.shape[:2] != (1, 4):
                raise RuntimeError(f"Unexpected box-head shape at stride {stride}: {tuple(box_ltrb.shape)}")
            if cls_logits.shape[-2:] != box_ltrb.shape[-2:]:
                raise RuntimeError(f"Class/box grids differ at stride {stride}")

            cls = cls_logits.sigmoid()[0, 0]
            ltrb = box_ltrb[0]
            grid_h, grid_w = cls.shape
            gy, gx = torch.meshgrid(
                torch.arange(grid_h, dtype=torch.float32, device=cls.device),
                torch.arange(grid_w, dtype=torch.float32, device=cls.device),
                indexing="ij",
            )
            cx, cy = gx + 0.5, gy + 0.5
            left, top, right, bottom = ltrb
            boxes = torch.stack(
                [(cx - left) * stride, (cy - top) * stride,
                 (cx + right) * stride, (cy + bottom) * stride],
                dim=-1,
            ).reshape(-1, 4)
            boxes_by_scale.append(boxes)
            scores_by_scale.append(cls.reshape(-1))

        boxes = torch.cat(boxes_by_scale, dim=0)
        scores = torch.cat(scores_by_scale, dim=0)
        valid = torch.isfinite(scores) & (scores > float(self.cfg.omniparser_conf))
        valid &= torch.isfinite(boxes).all(dim=1)
        boxes, scores = boxes[valid], scores[valid]
        if scores.numel() == 0:
            return []

        try:
            keep = self._nms(boxes, scores, float(self.cfg.omniparser_iou))
        except Exception:
            # Some Windows/TorchVision builds expose CPU NMS but fail to register the CUDA kernel.
            # Keep the detector usable without silently changing the model or its thresholds.
            keep = self._nms(boxes.cpu(), scores.cpu(), float(self.cfg.omniparser_iou)).to(boxes.device)

        boxes = boxes[keep] / scale
        boxes[:, 0::2].clamp_(0, width)
        boxes[:, 1::2].clamp_(0, height)
        scores = scores[keep]
        valid = (boxes[:, 2] > boxes[:, 0]) & (boxes[:, 3] > boxes[:, 1])
        boxes, scores = boxes[valid], scores[valid]
        if scores.numel() == 0:
            return []
        order = scores.argsort(descending=True)
        boxes, scores = boxes[order], scores[order]
        return [
            Detection(box=tuple(float(v) for v in box), score=float(score), label="icon")
            for box, score in zip(boxes.cpu().tolist(), scores.cpu().tolist())
        ]


class EdgeProposer:
    """Icon-sized regions from edges + contours (OpenCV). No learning, no external model."""

    name = "edge-proposals"

    def __init__(self, config: VisionConfig, dpi_scale: float = 1.0):
        self.cfg = config
        self.scale = dpi_scale

    def detect(self, image: Image.Image) -> list[Detection]:
        import cv2

        cfg = self.cfg
        gray = np.asarray(image.convert("L"))
        edges = cv2.Canny(gray, 40, 120)
        k = max(2, int(round(3 * self.scale)))
        joined = cv2.dilate(edges, np.ones((k, k), np.uint8), iterations=1)
        contours, _ = cv2.findContours(joined, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        lo, hi = cfg.proposal_min_px * self.scale, cfg.proposal_max_px * self.scale
        boxes = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            if lo <= w <= hi and lo <= h <= hi and 0.4 <= w / h <= 2.5:
                boxes.append((float(x), float(y), float(x + w), float(y + h)))
        boxes.sort(key=lambda b: -area(b))
        kept: list[tuple[float, float, float, float]] = []
        for b in boxes:   # one box per place; drop small boxes inside a kept one (parts of the same glyph)
            if all(iou(b, k_) < 0.3 and containment(b, k_) < 0.7 for k_ in kept):
                kept.append(b)
            if len(kept) >= cfg.proposal_max:
                break
        return [Detection(box=b, score=cfg.proposal_score, label="proposal") for b in kept]


class NoDetector:
    name = "none"

    def detect(self, image: Image.Image) -> list[Detection]:
        return []
