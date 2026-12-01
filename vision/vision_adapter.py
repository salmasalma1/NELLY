"""
The ONE place that touches the vision package. Everything else in the repo goes through here.

Contract:
    available() -> bool
    observe(screenshot=None, target=None, allow_vlm=False) -> dict   # a ScreenObservation (v0.3 / v0.4)
        raises on any failure; the caller turns that into needs_review (never a silent fake screen).
    ocr_worker_status() -> dict    # safe diagnostics: backend, started, running, pid (no text, no paths)
    shutdown()                     # closes the vision package's backends (the OCR worker process); also runs at exit

Rules:
  * The vision package is INSTALLED (pip install), never imported from a folder path
  * allow_vlm defaults to False: screenshots must not leave the machine unless we say so
  * OCR backend (NELLY_OCR_BACKEND): "inprocess" (default here: PaddleOCR inside this process, as before) or "process"
    (the isolated OCR worker, started on the first read and kept alive; needs the vision package's nelly_vision with
    ocr_process, and by the vision package's default a CUDA Paddle: NELLY_OCR_DEVICE, NELLY_OCR_PYTHON, NELLY_OCR_MODEL_CACHE,
    NELLY_OCR_STARTUP_TIMEOUT / REQUEST_TIMEOUT / SHUTDOWN_TIMEOUT). The vision package's own default is "process"; ours stays
    "inline" so a machine without the CUDA worker keeps working.
  * fields are returned exactly as the vision package names them; nothing is renamed or converted here
"""
import atexit
import math
import os
import queue
import threading

_perceiver = [None]
_last = [None]                  # the last observation object (the coordinate manager needs it, not a dict)
_shutdown_registered = [False]
# The vision package's own names are "inprocess" and "process"; the vision package's Perceiver also reads NELLY_OCR_BACKEND and refuses
# anything else, so "inprocess" is the value to put in .env. "inline" / "paddle" are accepted here only as aliases.
OCR_BACKENDS = {"inprocess": "inline", "in-process": "inline", "inline": "inline", "paddle": "inline",
                "process": "process", "subprocess": "process"}


class TargetRejected(Exception):
    """The vision package refused a click point. `.code` is their reason: stale, window_gone, window_resized, off_screen..."""
    def __init__(self, message="rejected", code="rejected"):
        super().__init__(message)
        self.code = code


def _import_perceiver():
    """Single import point. If the vision package renames the package/class, change only these lines."""
    from nelly_vision import Perceiver          # noqa: PLC0415
    return Perceiver


def available() -> bool:
    if os.getenv("NELLY_VISION", "").lower() in ("off", "0", "fake"):
        return False
    try:
        _import_perceiver()
        return True
    except Exception:                            # noqa: BLE001
        return False


def ocr_backend() -> str:
    """"inline" (OCR in this process) or "process" (the OCR worker) from NELLY_OCR_BACKEND; unset = in-process.
    Accepts the vision package's names ("inprocess", "process"). Anything else is a configuration error."""
    raw = os.getenv("NELLY_OCR_BACKEND", "inprocess").strip().lower() or "inprocess"
    if raw not in OCR_BACKENDS:
        raise ValueError(f"NELLY_OCR_BACKEND must be 'inprocess' or 'process' (the vision package's names), not {raw!r}")
    return OCR_BACKENDS[raw]


def _timeout_env(name: str, default: float) -> float:
    """A positive, finite number of seconds from the environment; anything else -> the default."""
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError, OverflowError):
        return default
    return value if 0 < value and math.isfinite(value) else default


def _ensure_memory_for_ocr_start() -> None:
    from vision.env_check import ensure_memory_for_ocr                    # noqa: PLC0415
    ensure_memory_for_ocr()            # F6: below the safe level OCR is never started (it crashed the process)


class _LazySubprocessOcrEngine:
    """The isolated OCR worker, owned here (from the vision package's bundle). The worker process starts on the first
    read, not at import, stays alive across screenshots, and is closed at exit. The memory floor is checked
    before the worker starts or restarts (that is when the models load). A failed worker is restarted once on
    the NEXT observation; the request that failed is not retried."""

    def __init__(self, config):
        self.languages = tuple(getattr(config, "ocr_langs", ("en",)))
        self._lock = threading.RLock()
        self._engine = None

    def read(self, image):
        with self._lock:
            if self._engine is None:
                _ensure_memory_for_ocr_start()
                from nelly_vision.ocr_process import SubprocessOcrEngine  # noqa: PLC0415  (the vision package)
                self._engine = SubprocessOcrEngine(
                    python_executable=os.getenv("NELLY_OCR_PYTHON") or None,
                    device=os.getenv("NELLY_OCR_DEVICE", "cuda"),
                    languages=self.languages,
                    model_cache=os.getenv("NELLY_OCR_MODEL_CACHE") or None,
                    startup_timeout_s=_timeout_env("NELLY_OCR_STARTUP_TIMEOUT", 120.0),
                    request_timeout_s=_timeout_env("NELLY_OCR_REQUEST_TIMEOUT", 60.0),
                    shutdown_timeout_s=_timeout_env("NELLY_OCR_SHUTDOWN_TIMEOUT", 5.0),
                )
            elif not self._engine.is_running:
                _ensure_memory_for_ocr_start()
                self._engine.restart()
            return self._engine.read(image)

    def close(self):
        with self._lock:
            engine, self._engine = self._engine, None
            if engine is not None:
                engine.close()


def ocr_worker_status() -> dict:
    """Safe diagnostics for the OCR backend: no OCR text, no model paths, no screenshots."""
    perceiver = _perceiver[0]
    if perceiver is None:
        try:
            backend = ocr_backend()
        except ValueError:
            backend = "invalid"
        return {"backend": backend, "started": False, "running": False, "pid": None}
    backend = getattr(perceiver, "_ocr", None)
    if isinstance(backend, _LazySubprocessOcrEngine):
        engine = backend._engine
        if engine is None:
            return {"backend": "process", "started": False, "running": False, "pid": None}
        info = getattr(engine, "worker_info", None) or {}
        return {"backend": "process", "started": True, "running": bool(engine.is_running), "pid": info.get("pid"),
                "device": info.get("device")}
    return {"backend": "inline", "started": True, "running": None, "pid": None}


def shutdown():
    """Close the vision package's backends (the OCR worker process). Safe when vision was never used."""
    perceiver, _perceiver[0], _last[0] = _perceiver[0], None, None
    close = getattr(perceiver, "close", None)
    if callable(close):
        close()


def _get():
    if _perceiver[0] is None:
        Perceiver = _import_perceiver()
        if ocr_backend() == "process":
            from nelly_vision.config import VisionConfig                  # noqa: PLC0415  (the vision package)
            config = VisionConfig()
            _perceiver[0] = Perceiver(config=config, ocr=_LazySubprocessOcrEngine(config))
        else:
            _perceiver[0] = Perceiver()                                    # inline PaddleOCR, as before
        if not _shutdown_registered[0]:
            atexit.register(shutdown)
            _shutdown_registered[0] = True
    return _perceiver[0]


DEFAULT_VISION_TIMEOUT_S = 180.0
_gen = [0]                       # call counter: a call that timed out must not overwrite a newer result
_busy = threading.Lock()         # one perception at a time (the Perceiver holds models and frame caches)


# --- one long-lived vision thread -------------------------------------------------------------------------
# Every look (and the warm-up) runs on ONE daemon thread that lives as long as the process. The vision package's UI Automation
# layer uses COM, which is per thread: a new short-lived thread per look crashed the process (COM 0x80010108,
# access violation). On this thread COM / UI Automation is initialised once, at start, when uiautomation exists.
_jobs = queue.Queue()
_vision_thread = [None]
_thread_lock = threading.Lock()


def _vision_thread_main():
    com = None
    try:
        import uiautomation as _auto                                    # noqa: PLC0415  (the vision package's UIA package)
        com = _auto.UIAutomationInitializerInThread()
        com.__enter__()
    except Exception:                                                   # noqa: BLE001  (not Windows / not installed)
        com = None
    while True:
        fn, box, done = _jobs.get()
        try:
            box["data"] = fn()
        except BaseException as e:                                      # noqa: BLE001  (handed to the caller)
            box["error"] = e
        finally:
            done.set()


def _ensure_vision_thread():
    with _thread_lock:
        t = _vision_thread[0]
        if t is None or not t.is_alive():
            t = threading.Thread(target=_vision_thread_main, name="nelly-vision", daemon=True)
            t.start()
            _vision_thread[0] = t
        return t


def _submit(fn):
    """Queue fn on the vision thread -> (box, done event). The caller decides how long to wait."""
    _ensure_vision_thread()
    box, done = {}, threading.Event()
    _jobs.put((fn, box, done))
    return box, done


_warm = {"started": False, "done": False}


def warmup() -> bool:
    """Load the vision package's models before the first real look (the first look costs about 16 s more than the others).

    It looks at a small blank picture, never at the screen, and it stores nothing (`_last` stays empty), so no
    click point can ever come from it. Any failure is swallowed: the first real look reports its own errors.
    Returns True when the models answered."""
    if not _busy.acquire(blocking=False):                 # a real look is already running: nothing to warm
        return False
    try:
        if ocr_backend() == "inline":
            _ensure_memory_for_ocr_start()                                # below the safe level: never start OCR
        from PIL import Image                                             # noqa: PLC0415
        from nelly_vision import capture as _cap                          # noqa: PLC0415
        p = _get()
        p.perceive_detailed(Image.new("RGB", (320, 240), "white"), target=None, screen=None, window=None,
                            screenshot_id=_cap.new_screenshot_id(), allow_vlm=False)
        _warm["done"] = True
        return True
    except BaseException:                                                 # noqa: BLE001  (never break a task)
        return False
    finally:
        _busy.release()


def warmup_async() -> bool:
    """Start warmup() once per process in the background, so it overlaps with planning (a model call that takes
    several seconds anyway). NELLY_WARMUP=0 turns it off. True when a warm-up thread was started now."""
    if os.getenv("NELLY_WARMUP", "1").lower() in ("0", "off", "false") or _warm["started"]:
        return False
    if not available():
        return False
    _warm["started"] = True
    _submit(warmup)                                      # same thread as the looks (COM / UI Automation)
    return True


def vision_timeout():
    """F5: seconds one observe() may take (NELLY_VISION_TIMEOUT, default 180; 0 or less = no limit)."""
    raw = os.getenv("NELLY_VISION_TIMEOUT")
    if raw is None:
        return DEFAULT_VISION_TIMEOUT_S
    try:
        v = float(raw)
    except ValueError:
        return DEFAULT_VISION_TIMEOUT_S
    return v if v > 0 else None


def observe(screenshot=None, target=None, allow_vlm: bool = False) -> dict:
    """One screen -> ScreenObservation 0.3 as a JSON-able dict. Raises on any failure, and TimeoutError when it
    takes longer than NELLY_VISION_TIMEOUT (the step then stops as needs_review instead of hanging).
    `screenshot` is a path / PIL image; None captures the real screen (monitor of the foreground window)."""
    _gen[0] += 1
    gen, limit = _gen[0], vision_timeout()

    def run():
        if not _busy.acquire(timeout=limit if limit else -1):
            raise TimeoutError(f"a previous vision call is still running after {limit:.0f} s "
                               "(NELLY_VISION_TIMEOUT)")
        try:
            return _observe_once(screenshot=screenshot, target=target, allow_vlm=allow_vlm, gen=gen)
        finally:
            _busy.release()

    box, done = _submit(run)                             # always on the long-lived vision thread
    if not done.wait(limit):                             # limit None = wait as long as it takes
        _gen[0] += 1                                     # abandon this call: its late result is never stored
        raise TimeoutError(f"vision took longer than {limit:.0f} s (NELLY_VISION_TIMEOUT)")
    if "error" in box:
        raise box["error"]
    return box["data"]


def _accepts_source(perceiver) -> bool:
    """True when this Perceiver's perceive_detailed takes a `source` argument (older packages do not)."""
    import inspect                                                        # noqa: PLC0415
    try:
        params = inspect.signature(perceiver.perceive_detailed).parameters
    except (TypeError, ValueError):
        return False
    return "source" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _observe_once(screenshot=None, target=None, allow_vlm: bool = False, gen=None) -> dict:
    if ocr_backend() == "inline":           # inline Paddle shares this process: check before every look
        _ensure_memory_for_ocr_start()      # (the worker backend checks before it starts or restarts)
    from nelly_vision import capture as _cap                              # noqa: PLC0415
    capture_screen, new_screenshot_id = _cap.capture_screen, _cap.new_screenshot_id
    p = _get()
    if screenshot is None:
        # NELLY_CAPTURE=window: only the foreground window is read (smaller picture = a much faster OCR).
        # The vision package's capture_window keeps the crop origin, so points still map back to the screen; it falls back
        # to the whole screen by itself when the window has no readable bounds.
        use_window = os.getenv("NELLY_CAPTURE", "").lower() == "window" and hasattr(_cap, "capture_window")
        image, screen, window = _cap.capture_window() if use_window else capture_screen()
    else:
        image, screen, window = screenshot, None, None
    kwargs = dict(target=target, screen=screen, window=window, screenshot_id=new_screenshot_id(),
                  allow_vlm=allow_vlm)
    if screenshot is None and _accepts_source(p):
        # The vision package's newer Perceiver marks every observation "offline_image" unless the caller says it came from a
        # live capture, and its CoordinateManager then refuses to turn any box into a click point.
        kwargs["source"] = "live_capture"
    res = p.perceive_detailed(image, **kwargs)
    obs = getattr(res, "observation", None)
    if obs is None:
        raise RuntimeError("nelly_vision returned no observation")
    data = obs.model_dump(mode="json")
    from vision.validate import SUPPORTED_MAJOR_MINOR, supported_version
    if not supported_version(data.get("schema_version")):
        raise ValueError(f"expected ScreenObservation {' or '.join(SUPPORTED_MAJOR_MINOR)}, "
                         f"got schema_version={data.get('schema_version')!r}")
    # what the coordinate manager needs later to turn a box into a click point
    grounding = getattr(res, "grounding", None)          # F3: the vision package's own answer for `target`, when it gives one
    if gen is not None and gen != _gen[0]:
        return data                                      # this call timed out and a newer one started: keep _last
    _last[0] = {"observation": obs, "screen": screen, "window": window, "screenshot_id": data.get("screenshot_id"),
                "grounding": grounding.model_dump(mode="json") if grounding is not None else None}
    return data


def last_grounding():
    """The vision package's GroundingResult (as a dict) for the target of the last observe() call, or None."""
    last = _last[0]
    return (last or {}).get("grounding")


def resolve_point(element_id, bbox_norm, observation_id=None):
    """
    (x, y) screen pixels for ONE element, from the vision package's CoordinateManager.resolve_target_point().
    Uses the last observation seen by observe() (kept in _last). Never computes pixels from the box itself.
    Must raise TargetRejected(code=...) when the vision package refuses (stale, window_gone, window_resized, off_screen...).

    The vision package: CoordinateManager().resolve_target_point(obs, element_id=None, *, bbox_norm=None, anchor=None,
    now=None) -> ScreenPoint (virtual-desktop physical px). element_id wins over bbox_norm when both are given.
    Their codes: dpi_unaware, stale (default max age 15 s from obs.captured_at), unknown_element, no_target,
    invalid_bbox, frame_mismatch, window_gone, window_minimized, window_resized, off_screen, off_window.
    Ours (no the vision package call made): no_observation, observation_mismatch.
    """
    last = _last[0]
    if last is None:
        raise TargetRejected("no observation yet: call observe() before resolving a point", code="no_observation")
    if observation_id is not None and observation_id != last["screenshot_id"]:
        raise TargetRejected(f"observation {observation_id!r} is not the last one seen "
                             f"({last['screenshot_id']!r}): re-perceive", code="observation_mismatch")
    from nelly_vision import CoordinateManager, TargetRejected as VisionRejected   # noqa: PLC0415
    try:
        # 15 s is the vision package's default. A human approval or a slow model between "look" and "click" can exceed it;
        # raise it for a test with NELLY_MAX_OBS_AGE (window moves/resizes are still checked by the vision package).
        max_age = float(os.getenv("NELLY_MAX_OBS_AGE", "15"))
        point = CoordinateManager(max_age_s=max_age).resolve_target_point(
            last["observation"], element_id, bbox_norm=bbox_norm)
    except VisionRejected as e:
        raise TargetRejected(str(e), code=e.code) from e
    return point.x, point.y
