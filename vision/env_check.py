"""
Read-only start-up checks for the vision side (F6). Nothing here starts a model or reads a secret.

    startup_warnings() -> [str]          # detector not set / missing, free memory too low
    print_startup_warnings(out=print)
    ensure_memory_for_ocr()              # raises MemoryError below the safe level: OCR is never started then

Why: with too little free memory PaddleOCR crashed the whole Python process (access violation, exit 139), and
without the detector weights (NELLY_OMNIPARSER_V3_WEIGHTS for the default YOLOv9 detector, NELLY_DETECTOR_WEIGHTS
with NELLY_DETECTOR_BACKEND=yolo) the vision package silently falls back to weak edge proposals.
"""
import os
from typing import Optional

DEFAULT_MIN_FREE_GB = 3.0


def min_free_gb() -> float:
    try:
        return float(os.getenv("NELLY_MIN_FREE_MEM_GB", DEFAULT_MIN_FREE_GB))
    except ValueError:
        return DEFAULT_MIN_FREE_GB


def free_commit_gb() -> Optional[float]:
    """Free commit memory (RAM + page file) in GB on Windows; None where it cannot be read."""
    try:
        import ctypes
        from ctypes import wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        return st.ullAvailPageFile / 2 ** 30
    except Exception:                                                   # noqa: BLE001  (not Windows)
        return None


def memory_warning() -> Optional[str]:
    free = free_commit_gb()
    if free is None or free >= min_free_gb():
        return None
    return (f"only {free:.1f} GB of free memory (RAM + page file); vision needs at least {min_free_gb():.1f} GB "
            "(NELLY_MIN_FREE_MEM_GB). Close other programs: OCR will not be started below this level.")


# which variable holds the weights of each detector backend (the vision package's nelly_vision/config.py)
DETECTOR_WEIGHT_VARS = {"omniparser_v3": "NELLY_OMNIPARSER_V3_WEIGHTS", "yolo": "NELLY_DETECTOR_WEIGHTS"}
DEFAULT_DETECTOR_BACKEND = "omniparser_v3"           # the vision package's default (nelly_vision/config.py)
# where the vision package looks when the variable is not set (nelly_vision/config.py: PROJECT_ROOT / models / ...)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_WEIGHTS = {"omniparser_v3": os.path.join(PROJECT_ROOT, "models", "omniparser_v3", "best.pt"),
                   "yolo": os.path.join(PROJECT_ROOT, "models", "nelly_ui_v2_pilot", "best.pt")}
MIN_WEIGHTS_BYTES = 1_000_000


def detector_backend() -> str:
    return os.getenv("NELLY_DETECTOR_BACKEND", DEFAULT_DETECTOR_BACKEND).strip().lower() or DEFAULT_DETECTOR_BACKEND


def detector_warning() -> Optional[str]:
    """A warning when the weights of the detector that will actually run are not set or not found."""
    backend = detector_backend()
    var = DETECTOR_WEIGHT_VARS.get(backend)
    if var is None:                                  # edge proposals / none: no learned detector on purpose
        return (f"NELLY_DETECTOR_BACKEND={backend}: no learned detector; perception uses weak proposals "
                f"(the agent refuses to act on them)")
    path = os.getenv(var)
    fallback = "vision falls back to weak edge proposals and the agent refuses to act"
    if not path:
        default = DEFAULT_WEIGHTS.get(backend)
        if default and os.path.isfile(default):
            return _size_warning(default, backend)
        try:
            shown = os.path.relpath(default, PROJECT_ROOT) if default else "its default path"
        except ValueError:                           # Windows: default on another drive than the project
            shown = default
        return (f"detector weights not found (detector {backend}): {var} is not set and there is no file at "
                f"{shown}. Put best.pt there or set {var} to its full path in .env; until then {fallback}")
    if not os.path.isfile(path):
        return (f"{var} points to a file that was not found ({os.path.basename(path)}; detector {backend}): "
                f"{fallback}")
    return _size_warning(path, backend)


def _size_warning(path: str, backend: str) -> Optional[str]:
    """A weights file of a few KB is a broken or unfinished download (the real detector is many MB)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    if size < MIN_WEIGHTS_BYTES:
        return (f"the detector weights file looks broken ({size} bytes, {os.path.basename(path)}; detector "
                f"{backend}): copy best.pt again")
    return None


def startup_warnings() -> list:
    return [w for w in (detector_warning(), memory_warning()) if w]


def print_startup_warnings(out=print) -> list:
    warnings = startup_warnings()
    for w in warnings:
        out(f"[startup] WARNING: {w}")
    return warnings


def ensure_memory_for_ocr() -> None:
    """Called before every perception: below the safe level, refuse instead of letting OCR crash the process."""
    w = memory_warning()
    if w:
        raise MemoryError(w)
