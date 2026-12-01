"""PaddleOCR 3.x text reader.

Windows notes from P0: import torch before paddle (they share one cuDNN DLL), and keep
enable_mkldnn=False (oneDNN crashes on CPU).
"""
from __future__ import annotations

import os
import inspect
import math

import numpy as np
from PIL import Image

from .config import VisionConfig
from .geometry import iou
from .types import OcrLine, OcrWord


def _supports_keyword(callable_, name: str) -> bool:
    """Check API capability without assuming a PaddleOCR major version."""
    try:
        return name in inspect.signature(callable_).parameters
    except (TypeError, ValueError):
        return False


def _word_box(box) -> tuple[float, float, float, float] | None:
    """Accept Paddle's documented xyxy boxes or returned four-corner polygons."""
    try:
        arr = np.asarray(box, dtype=float)
        if arr.shape == (4,):
            x1, y1, x2, y2 = arr.tolist()
        elif arr.shape == (4, 2):
            x1, y1 = arr.min(axis=0).tolist()
            x2, y2 = arr.max(axis=0).tolist()
        else:
            return None
        if not all(math.isfinite(v) for v in (x1, y1, x2, y2)) or x1 >= x2 or y1 >= y2:
            return None
        return float(x1), float(y1), float(x2), float(y2)
    except (TypeError, ValueError):
        return None


def _words_for_line(res, index: int, line_id: str, lang: str, score: float,
                    image_size: tuple[int, int]) -> list[OcrWord]:
    """Extract real word boxes only when Paddle returns aligned words and boxes.

    PaddleOCR distributions have varied in whether these keys are present and in nesting.
    A missing field or count mismatch safely disables word localization for that line.
    """
    texts = res.get("text_word")
    boxes = res.get("text_word_boxes")
    if texts is None or boxes is None:
        return []
    try:
        line_texts, line_boxes = texts[index], boxes[index]
        if isinstance(line_texts, str) or isinstance(line_boxes, np.ndarray) and line_boxes.shape == (4,):
            return []
        line_texts, line_boxes = list(line_texts), list(line_boxes)
    except (IndexError, TypeError):
        return []
    if not line_texts or len(line_texts) != len(line_boxes):
        return []

    width, height = image_size
    words = []
    for text, raw_box in zip(line_texts, line_boxes):
        text = str(text).strip()
        box = _word_box(raw_box)
        if not text or box is None:
            return []
        x1, y1, x2, y2 = box
        if x1 < 0 or y1 < 0 or x2 > width or y2 > height:
            return []
        words.append(OcrWord(box=box, text=text, score=score, parent_line_id=line_id, lang=lang))
    return words


class PaddleOcrEngine:
    def __init__(self, config: VisionConfig):
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        try:
            import torch  # noqa: F401  (load torch's cuDNN first)
        except ImportError:
            pass
        import paddle
        from paddleocr import PaddleOCR

        self.cfg = config
        want_gpu = config.resolved_device() == "cuda"
        device = "gpu" if want_gpu and paddle.device.is_compiled_with_cuda() else "cpu"
        self._predict_word_box: dict[str, bool] = {}
        self.engines = {}
        for lang in config.ocr_langs:
            kwargs = dict(device=device, enable_mkldnn=False,
                            text_detection_model_name=config.ocr_det_model,
                            text_recognition_model_name=config.ocr_rec_models[lang],
                            use_doc_orientation_classify=False, use_doc_unwarping=False,
                            use_textline_orientation=False)
            if _supports_keyword(PaddleOCR, "return_word_box"):
                kwargs["return_word_box"] = True
            engine = PaddleOCR(**kwargs)
            self.engines[lang] = engine
            self._predict_word_box[lang] = _supports_keyword(engine.predict, "return_word_box")

    def read(self, image: Image.Image) -> list[OcrLine]:
        bgr = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
        lines: list[OcrLine] = []
        for lang, engine in self.engines.items():
            predict_kwargs = {"return_word_box": True} if self._predict_word_box.get(lang) else {}
            res = engine.predict(bgr, **predict_kwargs)[0]
            rec_texts, rec_scores, rec_boxes = res["rec_texts"], res["rec_scores"], res["rec_boxes"]
            for i, (text, score, box) in enumerate(zip(rec_texts, rec_scores, rec_boxes)):
                if text.strip() and score >= self.cfg.ocr_min_score:
                    line_id = f"{lang}:{i}"
                    words = _words_for_line(res, i, line_id, lang, float(score), image.size)
                    lines.append(OcrLine(box=tuple(float(v) for v in box), text=text.strip(),
                                         score=float(score), lang=lang, line_id=line_id,
                                         words=words, word_localization="available" if words else "unavailable"))
        if len(self.engines) > 1:  # the same line read by two models: keep the more confident one
            lines.sort(key=lambda ln: -(ln.score or 0))
            kept: list[OcrLine] = []
            for ln in lines:
                if all(iou(ln.box, k.box) < 0.5 for k in kept):
                    kept.append(ln)
            lines = kept
        return lines
