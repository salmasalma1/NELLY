"""The perception pipeline: fast layer -> confidence gate -> VLM fallback (only when needed) -> observation.

    detect (OmniParser V3 by default) + read (OCR) -> fuse -> score -> gate
                                                   |- confident -> ScreenObservation (method "fast")
                                                   '- uncertain -> Qwen VL on the uncertain part only
                                                                   (pick the target among numbered
                                                                   candidates / caption icons / re-read text)
                                                                   -> validate, snap onto our boxes,
                                                                   re-score, re-gate
                                                                   -> ScreenObservation (method "hybrid")

If the VLM is unavailable (no key, rate limit, network) or blocked (sensitive screen + cloud VLM),
the fast result is returned and the reason is kept in observation.perception and .warnings.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from contracts.perception import (ElementType, GroundingResult, OcrLineObservation, OcrWordObservation,
                                  PerceptionMeta, ScreenInfo, ScreenObservation, UIElement, WindowInfo)

from .capture import new_screenshot_id
from .confidence import GateDecision, decide, names_target, normalize, score_elements
from .config import VisionConfig
from .fusion import fuse, fuse_uia
from .geometry import Box, area, center, clip, containment, iou, offset, pad, reading_order, to_norm
from .types import Candidate, Detector, OcrEngine, OcrLine, Vlm
from .grounding import GroundingResolver

log_ = logging.getLogger(__name__)

LOW_OCR = 0.7            # OCR lines below this are re-read by the VLM (when it can read)
MAX_GROUND_SHARE = 0.25  # grounding boxes bigger than this share of the window are rejected


def parallel_vision(device=None) -> bool:
    """NELLY_PARALLEL_VISION: 0 / off / false / no -> one after the other; any other value -> OCR runs beside
    the detector. Unset -> on for a CPU detector, off for a CUDA one: on one GPU the two models compete
    (GTX 1050 Ti: detect 0.25 s -> 0.85 s and a slower look when parallel, issue #105)."""
    value = os.getenv("NELLY_PARALLEL_VISION", "").strip().lower()
    if value:
        return value not in ("0", "off", "false", "no")
    return not str(device or "").lower().startswith("cuda")


@dataclass
class PerceptionResult:
    observation: ScreenObservation
    candidates: list[Candidate]          # same order as observation.elements
    fast_gate: GateDecision              # decision on the fast layer alone
    final_gate: GateDecision             # decision after the VLM (same as fast_gate if not used)
    vlm_log: list[str] = field(default_factory=list)   # what the VLM did, for debugging
    ocr_lines: list[OcrLine] = field(default_factory=list)
    grounding: GroundingResult | None = None           # only when a target was given


def _as_image(image) -> Image.Image:
    if isinstance(image, (str, Path)):
        return Image.open(image).convert("RGB")
    if isinstance(image, np.ndarray):
        return Image.fromarray(image).convert("RGB")
    return image.convert("RGB")


def window_region(window: WindowInfo | None, screen: ScreenInfo) -> Box | None:
    """Window bounds (virtual desktop) -> pixel box inside this screenshot, or None."""
    if window is None or window.bounds is None:
        return None
    b = clip(offset(window.bounds, -screen.left, -screen.top), screen.w, screen.h)
    return b if area(b) > 0 else None


def _unit(v: float | None) -> float | None:
    return None if v is None else round(min(1.0, max(0.0, float(v))), 4)


def _to_element(eid: str, c: Candidate, w: int, h: int) -> UIElement:
    bbox = to_norm(c.box, w, h)
    det = "proposal" if c.det_source == "proposal" else "detector"
    prov = tuple(p for p, has in ((det, c.det_score is not None), ("uia", c.uia_score is not None),
                                  ("ocr", c.ocr_score is not None), ("vlm", c.source == "vlm")) if has)
    grid = ",".join(str(round(v * 50)) for v in bbox)   # 2 % grid: survives small jitter between frames
    stable = hashlib.sha1(f"{c.type.value}|{grid}|{normalize(c.text)[:40]}".encode()).hexdigest()[:12]
    return UIElement(id=eid, type=c.type, text=c.text, description=c.description, bbox_norm=bbox,
                     confidence=c.confidence, source="vlm" if c.source == "vlm" else "fast",
                     clickable=c.clickable, provenance=prov, det_confidence=_unit(c.det_score),
                     ocr_confidence=_unit(c.ocr_score), stable_id=stable,
                     automation_id=c.automation_id, control_type=c.control_type,
                     native_hwnd=c.native_hwnd, native_process_id=c.native_process_id,
                     uia_enabled=c.uia_enabled, uia_offscreen=c.uia_offscreen,
                     uia_focusable=c.uia_focusable,
                     uia_has_keyboard_focus=c.uia_has_keyboard_focus,
                     uia_help_text=c.uia_help_text, uia_access_key=c.uia_access_key,
                     uia_item_status=c.uia_item_status, uia_framework_id=c.uia_framework_id,
                     uia_is_control_element=c.uia_is_control_element,
                     uia_is_content_element=c.uia_is_content_element)


def ground_target(res: PerceptionResult, target: str, cfg: VisionConfig) -> GroundingResult:
    """Resolve a target using the unified UIA + detector + OCR + VLM evidence set."""
    return GroundingResolver(cfg).resolve(
        target=target, screenshot_id=res.observation.screenshot_id,
        candidates=res.candidates, elements=res.observation.elements, gate=res.final_gate)


class Perceiver:
    """Holds the models (loaded on first use) and the last few frames for verification."""

    def __init__(self, config: VisionConfig | None = None, *, detector: Detector | None = None,
                 ocr: OcrEngine | None = None, vlm: Vlm | None = None, uia_provider=None, keep_frames: int = 8):
        self.cfg = config or VisionConfig()
        self._detector, self._ocr, self._vlm, self._uia_provider = detector, ocr, vlm, uia_provider
        self.frames: OrderedDict[str, Image.Image] = OrderedDict()
        self.keep_frames = keep_frames
        self.detector_warning: str | None = None
        self._ocr_executor: ThreadPoolExecutor | None = None
        self._ocr_executor_lock = threading.Lock()

    # ---- OCR beside the detector: ONE long-lived thread per Perceiver (never a new thread per look; the
    # in-process Paddle engine always runs on the same thread, like UI Automation on the vision thread)
    def _ocr_pool(self) -> ThreadPoolExecutor:
        with self._ocr_executor_lock:
            if self._ocr_executor is None:
                self._ocr_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nelly-ocr")
            return self._ocr_executor

    def _read_ocr(self, img) -> tuple:
        """(lines, exception or None, milliseconds). Never raises: an OCR failure must not discard detector boxes."""
        t = time.perf_counter()
        try:
            lines, exc = self.ocr.read(img) or [], None
        except Exception as e:                                          # noqa: BLE001
            lines, exc = [], e
        return lines, exc, (time.perf_counter() - t) * 1000

    # ---- lazy backends (so importing the package is cheap and tests need no models)
    @property
    def detector(self) -> Detector:
        """Use OmniParser V3 as the primary detector.

        The legacy NELLY YOLO is retained for an explicit rollback with
        NELLY_DETECTOR_BACKEND=yolo. OmniParser is never routed through Ultralytics.YOLO.
        """
        if self._detector is None:
            from .detector import EdgeProposer, NoDetector, OmniParserV3Detector, YoloDetector
            backend = self.cfg.detector_backend
            if backend == "omniparser_v3":
                self._detector = OmniParserV3Detector(self.cfg)
            elif backend == "yolo":
                try:
                    self._detector = YoloDetector(self.cfg)
                except FileNotFoundError as exc:
                    self._detector = EdgeProposer(self.cfg) if self.cfg.use_edge_proposals else NoDetector()
                    self.detector_warning = (f"no NELLY detector weights ({self.cfg.detector_weights}): fast path is "
                                             f"OCR + {self._detector.name}; icon targets can only be grounded via Qwen marks")
                    log_.warning("%s (%s)", self.detector_warning, exc)
            elif backend == "edge":
                self._detector = EdgeProposer(self.cfg)
            elif backend == "none":
                self._detector = NoDetector()
            else:
                raise ValueError(
                    f"Unsupported NELLY_DETECTOR_BACKEND={backend!r}; "
                    "choose 'yolo', 'omniparser_v3', 'edge', or 'none'"
                )
        return self._detector

    @property
    def ocr(self) -> OcrEngine:
        if self._ocr is None:
            backend = os.getenv("NELLY_OCR_BACKEND", "inprocess").strip().lower()
            if backend == "process":
                from .ocr_process import SubprocessOcrEngine
                self._ocr = SubprocessOcrEngine(
                    python_executable=os.getenv("NELLY_OCR_PYTHON") or None,
                    device=os.getenv("NELLY_OCR_DEVICE", self.cfg.resolved_device()),
                    languages=self.cfg.ocr_langs,
                )
            elif backend in {"inprocess", "paddle"}:
                from .ocr import PaddleOcrEngine
                self._ocr = PaddleOcrEngine(self.cfg)
            else:
                raise ValueError(
                    f"Unsupported NELLY_OCR_BACKEND={backend!r}; choose 'process' or 'inprocess'"
                )
        return self._ocr

    @property
    def vlm(self) -> Vlm:
        if self._vlm is None:
            if self.cfg.vlm_backend != "qwen":   # Florence-2 / OmniParser captioning are not runtime options
                raise ValueError(f"unsupported vlm_backend {self.cfg.vlm_backend!r}: only 'qwen' is supported")
            from .qwen_vlm import QwenVlm
            self._vlm = QwenVlm(self.cfg)
        return self._vlm

    @property
    def uia_provider(self):
        if self._uia_provider is None:
            if not self.cfg.uia_enabled:
                return None
            from .uia import WindowsUiaProvider
            self._uia_provider = WindowsUiaProvider(
                max_nodes=self.cfg.uia_max_nodes, max_depth=self.cfg.uia_max_depth,
                search_timeout_s=self.cfg.uia_search_timeout_s)
        return self._uia_provider

    def close(self) -> None:
        """Release owned backends that expose a close() lifecycle method.

        In particular, the isolated OCR backend owns a persistent subprocess.
        Injected test backends and the legacy in-process Paddle engine need no
        lifecycle action, so closing remains backwards-compatible.
        """
        with self._ocr_executor_lock:
            pool, self._ocr_executor = self._ocr_executor, None
        if pool is not None:
            pool.shutdown(wait=True)                                    # finish a running read before closing OCR
        ocr = self._ocr
        self._ocr = None
        closer = getattr(ocr, "close", None)
        if callable(closer):
            closer()
        uia = self._uia_provider
        self._uia_provider = None
        uia_closer = getattr(uia, "close", None)
        if callable(uia_closer):
            uia_closer()

    def frame(self, screenshot_id: str) -> Image.Image | None:
        return self.frames.get(screenshot_id)

    def warmup(self, vlm: bool = False) -> None:
        """Load the models and run them once: the first CUDA call costs several seconds."""
        img = Image.new("RGB", (640, 360), "white")
        self.detector.detect(img)
        self.ocr.read(img)
        if vlm and self.cfg.vlm_enabled and not getattr(self.vlm, "is_remote", False):
            self.vlm.caption([img.crop((0, 0, 64, 64))])   # local models only: a cloud call costs quota

    # ---- public API
    def perceive(self, image, **kwargs) -> ScreenObservation:
        """The perceive() the graph node calls. See perceive_detailed for the arguments."""
        return self.perceive_detailed(image, **kwargs).observation

    def _unique_uia_match(self, candidates: list[Candidate], target: str | None, region,
                          window: WindowInfo | None = None, win32_status: str = "unavailable") -> bool:
        """Whether one native control is strong enough to skip visual inference.

        Fast-path bypass requires a complete, self-consistent Win32 snapshot. UIA remains usable
        as a secondary evidence source when the snapshot is partial, but it cannot be the sole
        basis for skipping the detector/OCR path.
        """
        if not target or not candidates or not self.cfg.uia_fast_path:
            return False
        if not (win32_status == "available" and window is not None and window.hwnd
                and window.pid and window.root_owner_hwnd
                and window.foreground is True and window.foreground_hwnd == window.hwnd):
            return False
        from .uia import is_interactive_control
        matches = []
        for candidate in candidates:
            relevance = candidate.relevance(target)
            # A UIA Text leaf can share its label and rectangle with a Button/MenuItem.
            # It is not itself sufficient evidence for the UIA-only fast path.
            native_actionable_role = is_interactive_control(candidate.control_type or "")
            if (relevance >= max(self.cfg.relevance_threshold, self.cfg.uia_fast_path_relevance)
                    and (candidate.native_process_id is None or candidate.native_process_id in
                         {window.pid, window.root_owner_pid})
                    and candidate.uia_score is not None and candidate.uia_score >= 0.86
                    and candidate.uia_enabled is True and candidate.uia_offscreen is not True
                    and candidate.clickable is True and native_actionable_role and candidate.label):
                if region is not None and containment(candidate.box, region) < 0.8:
                    continue
                matches.append((candidate, relevance))
        if len(matches) != 1:
            return False
        candidate, _ = matches[0]
        return candidate.confidence >= self.cfg.uia_fast_path_confidence

    def perceive_detailed(self, image, *, target: str | None = None, screen: ScreenInfo | None = None,
                          window: WindowInfo | None = None, screenshot_id: str | None = None,
                          allow_vlm: bool = True, force_vlm: bool = False,
                          source: str = "offline_image", captured_at: datetime | None = None) -> PerceptionResult:
        """Run the complete Hybrid Perception pipeline.

        Live path order:
          Win32 state -> UIA -> (unique UIA fast-path OR OmniParser + OCR) -> evidence fusion
          -> confidence/grounding resolver -> optional privacy-gated VLM fallback.

        UIA is never queried for offline screenshots. All providers are read-only here; action
        execution remains in the Executor and coordinate conversion remains in CoordinateManager.
        """
        t_all = time.perf_counter()
        img = _as_image(image)
        w, h = img.size
        screen = screen or ScreenInfo(w=w, h=h, dpi_scale=1.0)
        captured_at = captured_at or screen.captured_at or datetime.now(timezone.utc)
        if (screen.w, screen.h) != (w, h):
            raise ValueError(f"image is {w}x{h} but ScreenInfo says {screen.w}x{screen.h}")
        sid = screenshot_id or new_screenshot_id()
        region = window_region(window, screen)
        timings: dict[str, float] = {}
        warnings: list[str] = []
        layers_attempted: list[str] = []
        layers_succeeded: list[str] = []

        # 1) Current Application State: Win32 identity, owner chain, focus, geometry and DPI.
        if source == "live_capture":
            layers_attempted.append("win32")
            from .win32_state import state_status
            win32_status = state_status(window)
            if win32_status == "available":
                layers_succeeded.append("win32")
            elif win32_status == "partial":
                layers_succeeded.append("win32_partial")
                warnings.append("Win32 foreground state is partial; UIA cannot use the fast-path bypass")
            else:
                warnings.append("Win32 foreground window metadata unavailable")
        else:
            win32_status = "offline"

        # 2) Native accessibility tree. UIA is scoped to the exact HWND returned by Win32.
        from .uia import UiaSnapshot
        uia_snapshot = UiaSnapshot(status="not_attempted")
        uia_candidates: list[Candidate] = []
        if source == "live_capture" and self.cfg.uia_enabled:
            layers_attempted.append("uia")
            t = time.perf_counter()
            try:
                provider = self.uia_provider
                if provider is None:
                    uia_snapshot = UiaSnapshot(status="unavailable", error="UIA provider disabled")
                elif window is None or not window.hwnd:
                    uia_snapshot = UiaSnapshot(status="unavailable", error="foreground HWND unavailable")
                else:
                    uia_snapshot = provider.read(window.hwnd, expected_root_owner=window.root_owner_hwnd)
                if uia_snapshot.status == "available":
                    layers_succeeded.append("uia")
                    if uia_snapshot.error:
                        warnings.append(f"UIA partial snapshot: {uia_snapshot.error}")
                    uia_candidates = fuse_uia([], uia_snapshot.controls, screen=screen, width=w, height=h,
                                               dpi_scale=screen.dpi_scale)
                elif uia_snapshot.status in {"unavailable", "error"}:
                    warnings.append(f"UIA {uia_snapshot.status}: {uia_snapshot.error or 'no details'}")
                elif uia_snapshot.status == "empty":
                    warnings.append("UIA returned no visible controls; continuing with visual perception")
            except Exception as exc:
                uia_snapshot = UiaSnapshot(status="error", error=f"{type(exc).__name__}: {str(exc)[:220]}")
                warnings.append(f"UIA error: {uia_snapshot.error}")
            timings["uia"] = (time.perf_counter() - t) * 1000
        elif source == "live_capture" and not self.cfg.uia_enabled:
            uia_snapshot = UiaSnapshot(status="not_attempted", error="disabled by NELLY_UIA_ENABLED")

        # 3) UIA-first fast path. Only a unique, enabled native actionable control with fresh
        # Win32 scope is allowed to bypass OmniParser/OCR. Ambiguity always falls back to vision.
        ui_fast = False
        cands: list[Candidate] = []
        lines: list[OcrLine] = []
        detector = None
        layer_errors: dict[str, str] = {}
        if uia_candidates:
            score_elements(uia_candidates, w, h, self.cfg, screen.dpi_scale)
            ui_fast = (source == "live_capture" and not force_vlm
                       and self._unique_uia_match(uia_candidates, target, region, window, win32_status))
        if ui_fast:
            cands = uia_candidates
            layers_attempted.append("evidence_fusion")
            layers_succeeded.extend(["uia_fast_path", "evidence_fusion"])
            timings["uia_fast_path"] = 0.0
        else:
            # 4) Visual fallback: OmniParser V3 + isolated OCR. Each source is isolated so a
            # detector crash does not discard readable text, and an OCR worker failure does
            # not discard visual controls or UIA evidence.
            layers_attempted.extend(["omniparser", "ocr"])
            # OCR starts first on its own long-lived thread and runs WHILE the detector runs here (both libraries
            # release the GIL; measured 23.3 s -> 13.7 s per look on CPU). NELLY_PARALLEL_VISION=0: one after the other.
            # A detector on CUDA runs them one after the other unless NELLY_PARALLEL_VISION is set (see parallel_vision).
            dets = []
            detector = None
            try:
                detector = self.detector
            except Exception:
                pass                                   # the same error is raised and recorded again below
            ocr_future = (self._ocr_pool().submit(self._read_ocr, img)
                          if parallel_vision(getattr(detector, "device", None)) else None)
            t = time.perf_counter()
            try:
                detector = self.detector
                if hasattr(detector, "scale"):
                    detector.scale = screen.dpi_scale
                dets = detector.detect(img) or []
                detector_layer = ("omniparser" if getattr(detector, "name", "").startswith("omniparser")
                                  else "detector")
                layers_succeeded.append(detector_layer)
            except Exception as exc:
                layer_errors["omniparser"] = f"{type(exc).__name__}: {str(exc)[:220]}"
                warnings.append(f"OmniParser/detector failed; continuing with OCR/UIA ({layer_errors['omniparser']})")
                detector = None
                # Edge proposals are a bounded, non-semantic fallback. They are never treated
                # as learned detector evidence and cannot ground icon semantics by themselves.
                if self.cfg.use_edge_proposals and self.cfg.detector_backend in {"omniparser_v3", "yolo"}:
                    try:
                        from .detector import EdgeProposer
                        detector = EdgeProposer(self.cfg)
                        detector.scale = screen.dpi_scale
                        dets = detector.detect(img) or []
                        layers_succeeded.append("edge_proposals")
                    except Exception as edge_exc:
                        layer_errors["edge_proposals"] = f"{type(edge_exc).__name__}: {str(edge_exc)[:180]}"
                        warnings.append(f"Edge proposal fallback unavailable ({layer_errors['edge_proposals']})")
            timings["detect"] = (time.perf_counter() - t) * 1000

            if ocr_future is not None:
                try:
                    lines, ocr_exc, ocr_ms = ocr_future.result()
                except Exception as exc:                                # noqa: BLE001  (the pool itself failed)
                    lines, ocr_exc, ocr_ms = [], exc, 0.0
            else:
                lines, ocr_exc, ocr_ms = self._read_ocr(img)
            if ocr_exc is None:
                layers_succeeded.append("ocr")
            else:
                layer_errors["ocr"] = f"{type(ocr_exc).__name__}: {str(ocr_exc)[:220]}"
                warnings.append(f"OCR failed; continuing with detector/UIA evidence ({layer_errors['ocr']})")
            timings["ocr"] = ocr_ms
            if ocr_future is not None:
                timings["detect_ocr_wall"] = (time.perf_counter() - t) * 1000     # t = detector start

            t = time.perf_counter()
            layers_attempted.append("evidence_fusion")
            try:
                cands = fuse(dets, lines, w, h, self.cfg, screen.dpi_scale)
            except Exception as exc:
                layer_errors["fusion"] = f"{type(exc).__name__}: {str(exc)[:220]}"
                warnings.append(f"Visual evidence fusion failed; UIA evidence will be retained ({layer_errors['fusion']})")
                cands = []
            if uia_snapshot.controls:
                try:
                    cands = fuse_uia(cands, uia_snapshot.controls, screen=screen, width=w, height=h,
                                     dpi_scale=screen.dpi_scale)
                    layers_succeeded.append("uia_fusion")
                except Exception as exc:
                    layer_errors["uia_fusion"] = f"{type(exc).__name__}: {str(exc)[:180]}"
                    warnings.append(f"UIA evidence fusion failed ({layer_errors['uia_fusion']})")
            cands = score_elements(cands, w, h, self.cfg, screen.dpi_scale)
            if "fusion" not in layer_errors:
                layers_succeeded.append("evidence_fusion")
            timings["fuse_score"] = (time.perf_counter() - t) * 1000

        fast_gate = decide(cands, self.cfg, target, region)
        gate, vlm_log = fast_gate, []
        meta = PerceptionMeta(
            target=target, detector=getattr(detector, "name", type(detector).__name__) if detector else None,
            fallback_triggered=bool(fast_gate.use_vlm or force_vlm),
            fallback_reasons=list(fast_gate.reasons) + (["forced re-perception"] if force_vlm else []),
            layers_attempted=layers_attempted, layers_succeeded=layers_succeeded,
            uia_status=uia_snapshot.status, uia_error=uia_snapshot.error,
            uia_element_count=len(uia_snapshot.controls), win32_state_status=win32_status,
            ocr_backend=(type(self._ocr).__name__ if self._ocr is not None else None),
            layer_errors=layer_errors,
        )
        if meta.fallback_triggered and allow_vlm and self.cfg.vlm_enabled:
            remote = self._is_remote_vlm()
            remote_opt_in = os.getenv("NELLY_ALLOW_REMOTE_VLM", "0").strip().lower() in {"1", "true", "yes", "on"}
            if remote and not remote_opt_in:
                meta.vlm_error = "remote VLM blocked by privacy policy; set NELLY_ALLOW_REMOTE_VLM=1 to opt in"
                warnings.append(meta.vlm_error)
            else:
                blocked = self._remote_blocked(lines, uia_snapshot.controls)
                if blocked:
                    meta.vlm_error = f"cloud VLM skipped: the screen shows {blocked!r}"
                    warnings.append(meta.vlm_error)
                else:
                    meta.layers_attempted.append("vlm")
                    t = time.perf_counter()
                    try:
                        vlm = self.vlm
                        meta.vlm_backend = getattr(vlm, "backend_name", type(vlm).__name__)
                        meta.vlm_model = getattr(vlm, "model_name", None)
                        vlm_log = self._fallback(img, cands, fast_gate, target, region, force_vlm, window)
                        if vlm_log:
                            meta.layers_succeeded.append("vlm")
                    except Exception as exc:
                        meta.vlm_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                        warnings.append(f"VLM fallback failed, fast result kept ({meta.vlm_error})")
                        log_.warning("VLM fallback failed: %s", meta.vlm_error)
                    cands = score_elements(cands, w, h, self.cfg, screen.dpi_scale)
                    gate = decide(cands, self.cfg, target, region)
                    timings["vlm"] = (time.perf_counter() - t) * 1000
        elif meta.fallback_triggered and allow_vlm and not self.cfg.vlm_enabled:
            warnings.append("VLM fallback required but disabled by configuration")
        elif meta.fallback_triggered:
            warnings.append("VLM fallback wanted but not allowed for this call")

        # UIA-only is still a hybrid observation: the native tree is an additional first-class source.
        meta.method = "hybrid" if (uia_snapshot.status == "available" or vlm_log) else "fast"
        timings["total"] = (time.perf_counter() - t_all) * 1000

        order = reading_order([c.box for c in cands])
        cands = [cands[i] for i in order]
        elements = [_to_element(f"e{n}", c, w, h) for n, c in enumerate(cands, start=1)]
        line_order = reading_order([ln.box for ln in lines])
        ocr_observations = []
        for i in line_order:
            ln = lines[i]
            line_id = ln.line_id or f"{ln.lang}:{i}"
            words = [OcrWordObservation(text=word.text, bbox_norm=to_norm(word.box, w, h),
                                        confidence=_unit(word.score), parent_line_id=line_id,
                                        lang=word.lang) for word in ln.words]
            ocr_observations.append(OcrLineObservation(
                text=ln.text, bbox_norm=to_norm(ln.box, w, h), confidence=_unit(ln.score),
                line_id=line_id, lang=ln.lang, words=words,
                word_localization="available" if words else "unavailable"))
        obs = ScreenObservation(
            screenshot_id=sid, captured_at=captured_at, source=source,
            elements=elements, ocr_lines=ocr_observations, screen=screen, window=window,
            ocr_text="\n".join(lines[i].text for i in line_order),
            confidence=gate.confidence, vlm_used=bool(vlm_log),
            timings_ms={k: round(v, 1) for k, v in timings.items()},
            perception=meta, warnings=warnings)

        self.frames[sid] = img
        while len(self.frames) > self.keep_frames:
            self.frames.popitem(last=False)
        # Gates index the pre-reading-order list; remap to the serialized element order.
        remap = {old: new for new, old in enumerate(order)}
        for g in {id(fast_gate): fast_gate, id(gate): gate}.values():
            g.uncertain = sorted(remap[i] for i in g.uncertain if i in remap)
            for match in g.matches:
                match.index = remap.get(match.index, match.index)
        result = PerceptionResult(obs, cands, fast_gate, gate, vlm_log, lines)
        if target:
            meta.layers_attempted.append("grounding_resolver")
            try:
                result.grounding = ground_target(result, target, self.cfg)
                meta.layers_succeeded.append("grounding_resolver")
            except Exception as exc:
                error = f"{type(exc).__name__}: {str(exc)[:220]}"
                meta.layer_errors["grounding_resolver"] = error
                result.grounding = GroundingResult(
                    target=target, screenshot_id=sid, status="ambiguous", confidence=0.0,
                    method="none", reason=f"grounding resolver failed closed: {error}")
                warnings.append(f"grounding resolver failed closed ({error})")
            meta.grounding_status = result.grounding.status
            meta.grounding_method = result.grounding.method
            meta.grounding_element_id = result.grounding.element_id
            if result.grounding.status != "grounded":
                warning = f"grounding_{result.grounding.status}: {result.grounding.reason}"
                warnings.append(warning)
                obs.warnings.append(warning)
            # Keep the serialized observation and trace diagnostics in sync with the resolver.
            obs.perception = meta
        return result

    def _is_remote_vlm(self) -> bool:
        if self._vlm is not None:
            return bool(getattr(self._vlm, "is_remote", False))
        return self.cfg.vlm_backend == "qwen" and not self.cfg.qwen_base_url.startswith(
            ("http://localhost", "http://127.0.0.1", "http://[::1]"))

    def _remote_blocked(self, lines: list[OcrLine], uia_controls=()) -> str | None:
        """A cloud VLM must not see screens with secrets on them.

        Check OCR text AND native UIA labels before constructing a remote VLM request. UIA
        controls marked as password fields are intentionally nameless in the provider.
        A local VLM server is exempt.
        """
        remote = self._is_remote_vlm()
        if not remote:
            return None
        controls = list(uia_controls or ())
        # A UIA password edit may intentionally have its Name/Value stripped by the provider.
        # Its IsPassword flag is still sufficient to block sending the screenshot to a cloud VLM.
        if any(bool(getattr(control, "is_password", False)) for control in controls):
            return "password field detected by Windows UI Automation"
        evidence = [ln.text for ln in lines]
        evidence.extend(str(getattr(control, "name", "") or "") for control in controls)
        text = normalize(" ".join(evidence))
        return next((k for k in self.cfg.vlm_remote_block_keywords if normalize(k) in text), None)

    # ---- VLM fallback
    def _crop(self, img: Image.Image, box: Box, frac: float) -> Image.Image:
        return img.crop(tuple(int(round(v)) for v in pad(box, frac, img.width, img.height)))

    def _fallback(self, img: Image.Image, cands: list[Candidate], gate: GateDecision,
                  target: str | None, region: Box | None, force: bool,
                  window: WindowInfo | None = None) -> list[str]:
        """Ask the VLM about the uncertain parts only; write validated answers into the candidates.

        With a target and a VLM that can select (Qwen): one call, "which numbered candidate is the
        target?" (_select). Otherwise (no target, or a ground-only VLM):
        1) caption textless elements (icons) so they get a meaning
        2) re-read weak OCR text                          (VLMs that can read)
        3) ground the target phrase in the active window  (VLMs that can ground): finds a missing
           target, or breaks a tie between repeated elements ("OK" twice)
        """
        vlm, cfg, log = self.vlm, self.cfg, []
        roi = region or (0.0, 0.0, float(img.width), float(img.height))
        can_ground = getattr(vlm, "can_ground", False)
        matched = any(m.relevance >= cfg.relevance_threshold for m in gate.matches)

        def in_roi(c: Candidate) -> bool:
            return region is None or containment(c.box, roi) >= 0.5

        if target and hasattr(vlm, "select_target"):
            return self._select(img, cands, gate, target, roi, in_roi, window)

        # 1) textless elements: the uncertain ones, or all clickable ones when the target is missing
        want = set(gate.uncertain)
        if force or (target and not matched):
            want |= {i for i, c in enumerate(cands) if c.clickable}
        todo = [i for i in want if not cands[i].label and in_roi(cands[i])]
        todo.sort(key=lambda i: -(cands[i].det_score or 0))
        todo = todo[:cfg.vlm_max_crops]
        if todo:
            caps = vlm.caption([self._crop(img, cands[i].box, cfg.vlm_crop_pad) for i in todo])
            for i, cap in zip(todo, caps):
                if cap:
                    cands[i].description, cands[i].source = cap, "vlm"
                    cands[i].vlm_score = cfg.vlm_box_confidence
            log.append(f"captioned {len(todo)} elements")

        # 2) weak OCR text (unknown OCR scores are not "weak")
        weak = [i for i, c in enumerate(cands)
                if c.text and c.ocr_score is not None and c.ocr_score < LOW_OCR and in_roi(c)]
        weak = weak[:cfg.vlm_max_crops]
        if weak and can_ground:
            reads = vlm.read_text([self._crop(img, cands[i].box, 0.1) for i in weak])
            for i, txt in zip(weak, reads):
                if txt and txt != cands[i].text:
                    cands[i].text, cands[i].source = txt, "vlm"
                    cands[i].vlm_score = cfg.vlm_box_confidence
                    cands[i].ocr_score = max(cands[i].ocr_score or 0, LOW_OCR)
            log.append(f"re-read {len(weak)} low-confidence texts")

        # 3) grounding: target still missing, or several elements match it
        if target and can_ground:
            still_missing = max((c.relevance(target) for c in cands), default=0.0) < cfg.relevance_threshold
            if still_missing or gate.uncertain:
                rx, ry = int(roi[0]), int(roi[1])
                boxes = [offset(b, rx, ry) for b in vlm.ground(img.crop(tuple(int(v) for v in roi)), target)]
                # a "box" covering most of the window is the model giving up, not an answer
                boxes = [b for b in boxes if area(b) <= MAX_GROUND_SHARE * area(roi)]
                for b in boxes[:3]:
                    hit = max(range(len(cands)), key=lambda i: iou(cands[i].box, b), default=None)
                    if hit is not None and iou(cands[hit].box, b) >= 0.5:
                        # detector and VLM agree on the place: trust it more
                        self._mark_grounded(cands[hit], target, "", cfg.vlm_confirmed_confidence, "vlm_box_snapped")
                    elif still_missing:
                        # VLM alone: kept below the gate, so the observation stays "uncertain"
                        cands.append(Candidate(box=b, type=ElementType.OTHER, description=target,
                                               clickable=True, source="vlm", grounded=True,
                                               ground_method="vlm_box_only", vlm_score=cfg.vlm_alone_confidence))
                log.append(f"grounded {target!r}: {len(boxes)} box(es)")
        return log

    def _mark_grounded(self, c: Candidate, target: str, vlm_desc: str, trust: float, method: str,
                       img: Image.Image | None = None, log: list[str] | None = None) -> None:
        """Record a VLM choice. It is trusted (confirmed) only with independent evidence: the element's
        own OCR text / description already matches the target (the VLM only broke a tie), or a second
        VLM call on a zoomed crop of just this element says it is the target. Unconfirmed choices stay
        below the gate: the best guess of an 'ambiguous' GroundingResult, never 'grounded'."""
        own_match = c.relevance(target) >= self.cfg.relevance_threshold
        confirmed = own_match
        if not own_match and self.cfg.vlm_verify_selection and img is not None and hasattr(self.vlm, "verify_target"):
            v = self.vlm.verify_target(img, c.box, target)
            # the "yes" must also NAME the target: a related control (a panel toggle for "Terminal tab") is not it
            named = names_target(target, v.what)
            confirmed = v.match and v.confidence >= self.cfg.vlm_verify_min_confidence and named
            if log is not None:
                log.append(f"crop check: {'confirmed' if confirmed else 'rejected'} "
                           f"(match={v.match}, confidence {v.confidence:.2f}, saw {v.what[:40]!r}"
                           f"{'' if named or not v.match else ', description does not name the target'})")
        if not own_match:
            what = vlm_desc or c.description
            c.description = f"{target} ({what})" if what and normalize(what) != normalize(target) else target
        elif vlm_desc and not c.description:
            c.description = vlm_desc
        c.source, c.grounded, c.ground_method, c.vlm_confirmed = "vlm", True, method, confirmed
        c.vlm_score = trust if confirmed else min(trust, self.cfg.vlm_alone_confidence)

    def _snap(self, box: Box, cands: list[Candidate], in_roi) -> int | None:
        """Our own element that a VLM box points at: best IoU above vlm_snap_iou, else the smallest
        element holding the box centre (and not hugely bigger than the box). None: no match."""
        pool = [i for i, c in enumerate(cands) if in_roi(c) and c.ground_method != "vlm_box_only"]
        if not pool:
            return None
        best = max(pool, key=lambda i: iou(cands[i].box, box))
        if iou(cands[best].box, box) >= self.cfg.vlm_snap_iou:
            return best
        cx, cy = center(box)
        holders = [i for i in pool if cands[i].box[0] <= cx <= cands[i].box[2] and cands[i].box[1] <= cy <= cands[i].box[3]
                   and area(cands[i].box) <= 25 * max(area(box), 1.0)]
        return min(holders, key=lambda i: area(cands[i].box)) if holders else None

    def _agree(self, box: Box, c_box: Box, roi: Box) -> bool:
        if iou(box, c_box) >= self.cfg.vlm_snap_iou:
            return True
        (ax, ay), (bx, by) = center(box), center(c_box)
        diag = math.hypot(roi[2] - roi[0], roi[3] - roi[1])
        inside_box = box[0] <= bx <= box[2] and box[1] <= by <= box[3]
        return inside_box or math.hypot(ax - bx, ay - by) <= self.cfg.vlm_agree_dist * diag

    def _select(self, img: Image.Image, cands: list[Candidate], gate: GateDecision, target: str,
                roi: Box, in_roi, window: WindowInfo | None) -> list[str]:
        """Set-of-Mark target selection. The VLM answers with a candidate number (and maybe a box);
        both are checked against our boxes before anything is trusted:
        - mark (+ agreeing box)      -> that element is grounded       (method vlm_selection)
        - mark and box disagree      -> nothing grounded, stays ambiguous
        - box only, snaps to ours    -> that element is grounded       (method vlm_box_snapped)
        - box only, no element there -> new VLM-only element below the gate (vlm_box_only)
        - not found / invalid reply  -> nothing changes; the observation stays uncertain
        """
        cfg, log = self.cfg, []
        priority = set(gate.uncertain) | {m.index for m in gate.matches}
        pool = [i for i, c in enumerate(cands) if in_roi(c) and (c.label or c.clickable)]
        pool.sort(key=lambda i: (i not in priority, -cands[i].relevance(target), not cands[i].clickable,
                                 not cands[i].label, -cands[i].confidence))
        chosen: list[int] = []
        for i in pool:   # one mark per place: overlapping boxes would hide each other's numbers
            if all(iou(cands[i].box, cands[k].box) < cfg.vlm_mark_dedup_iou for k in chosen):
                chosen.append(i)
            if len(chosen) == cfg.vlm_max_candidates:
                break
        pool = chosen
        pool = [pool[k] for k in reading_order([cands[i].box for i in pool])]   # numbers in reading order
        rx, ry = roi[0], roi[1]
        crop = img.crop(tuple(int(v) for v in roi))
        listed = set(sorted((i for i in pool if cands[i].label),
                            key=lambda i: (-cands[i].relevance(target), -cands[i].confidence))[:cfg.vlm_max_listed_labels])
        marks = [(n, offset(cands[i].box, -rx, -ry), cands[i].label if i in listed else "")
                 for n, i in enumerate(pool, start=1)]
        context = f"active window: {window.title}" if window is not None and window.title else ""

        sel = self.vlm.select_target(crop, target, marks, context)
        if not sel.found:
            log.append(f"select {target!r}: not found ({sel.reason[:100] or 'no reason'})")
            return log
        box = offset(sel.box, rx, ry) if sel.box else None
        if box is not None and area(box) > MAX_GROUND_SHARE * area(roi):
            log.append("select: VLM box covers most of the window, ignored")
            box = None
        trust = min(cfg.vlm_confirmed_confidence, sel.confidence)

        if sel.mark is not None:
            i = pool[sel.mark - 1]
            if box is None or self._agree(box, cands[i].box, roi):
                log.append(f"select {target!r}: mark {sel.mark} (confidence {sel.confidence:.2f})")
                self._mark_grounded(cands[i], target, sel.description, trust, "vlm_selection", img, log)
            else:
                log.append(f"select {target!r}: mark {sel.mark} and box disagree, not trusted")
            return log
        if box is None:
            log.append(f"select {target!r}: no usable mark or box")
            return log
        j = self._snap(box, cands, in_roi)
        if j is not None:
            log.append(f"select {target!r}: box snapped to an element (confidence {sel.confidence:.2f})")
            self._mark_grounded(cands[j], target, sel.description, trust, "vlm_box_snapped", img, log)
        else:
            cands.append(Candidate(box=box, type=ElementType.OTHER, description=target, clickable=True,
                                   source="vlm", grounded=True, ground_method="vlm_box_only",
                                   vlm_score=min(trust, cfg.vlm_alone_confidence)))
            log.append(f"select {target!r}: VLM-only box, no element there (kept below the gate)")
        return log
