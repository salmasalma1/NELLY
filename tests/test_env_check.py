import os as _o0; _o0.environ.setdefault("NELLY_DRY_RUN", "1")  # tests never move the real mouse
"""F6: one list of the environment variables (docs/ENVIRONMENT.md) that names every NELLY_* setting the code
reads; start-up warnings when the real detector is not set or free memory is low (read-only checks); and OCR is
never started when free memory is below the safe level. Fakes only."""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, ".")
os.environ.pop("NELLY_LIVE_INPUT", None)
from vision import env_check as EC                                   # noqa: E402

# 1) memory: read-only number, warning below the safe level (default 3 GB, NELLY_MIN_FREE_MEM_GB)
EC.free_commit_gb = lambda: 1.4
os.environ.pop("NELLY_MIN_FREE_MEM_GB", None)
w = EC.memory_warning()
assert w and "1.4" in w and "3.0" in w, w
try:
    EC.ensure_memory_for_ocr()
    raise AssertionError("OCR allowed with 1.4 GB free")
except MemoryError as e:
    assert "NELLY_MIN_FREE_MEM_GB" in str(e), e
os.environ["NELLY_MIN_FREE_MEM_GB"] = "1"
assert EC.memory_warning() is None
EC.ensure_memory_for_ocr()                                          # above the (lowered) level: allowed
os.environ.pop("NELLY_MIN_FREE_MEM_GB")
EC.free_commit_gb = lambda: None                                    # unknown (not Windows): never blocks
assert EC.memory_warning() is None
EC.ensure_memory_for_ocr()

# 2) detector: the warning names the variable of the detector that will run; not set / missing -> warning
for var in ("NELLY_DETECTOR_WEIGHTS", "NELLY_OMNIPARSER_V3_WEIGHTS", "NELLY_DETECTOR_BACKEND"):
    os.environ.pop(var, None)
assert "NELLY_OMNIPARSER_V3_WEIGHTS" in EC.detector_warning()                # default backend: YOLOv9 (omniparser_v3)
with tempfile.NamedTemporaryFile(suffix=".pt", delete=False) as f:
    f.write(b"\0" * (EC.MIN_WEIGHTS_BYTES + 1))                             # weights-sized fake file
    path = f.name
os.environ["NELLY_DETECTOR_WEIGHTS"] = path                                   # the OTHER detector's variable
assert "NELLY_OMNIPARSER_V3_WEIGHTS" in EC.detector_warning()                 # does not silence the warning
os.environ["NELLY_OMNIPARSER_V3_WEIGHTS"] = path
assert EC.detector_warning() is None
os.environ["NELLY_OMNIPARSER_V3_WEIGHTS"] = os.path.join(tempfile.gettempdir(), "no_such_weights_123.pt")
assert "not found" in EC.detector_warning() and "omniparser_v3" in EC.detector_warning()
os.environ["NELLY_DETECTOR_BACKEND"] = "yolo"                                 # the legacy detector
os.environ.pop("NELLY_DETECTOR_WEIGHTS")
assert "NELLY_DETECTOR_WEIGHTS" in EC.detector_warning()
os.environ["NELLY_DETECTOR_WEIGHTS"] = path
assert EC.detector_warning() is None
os.environ["NELLY_DETECTOR_BACKEND"] = "none"
assert "no learned detector" in EC.detector_warning()
# variable not set: the DEFAULT file decides (models/omniparser_v3/best.pt); a found default gives no warning
for var in ("NELLY_DETECTOR_WEIGHTS", "NELLY_OMNIPARSER_V3_WEIGHTS", "NELLY_DETECTOR_BACKEND"):
    os.environ.pop(var, None)
saved = dict(EC.DEFAULT_WEIGHTS)
EC.DEFAULT_WEIGHTS["omniparser_v3"] = path
assert EC.detector_warning() is None
EC.DEFAULT_WEIGHTS["omniparser_v3"] = os.path.join(tempfile.gettempdir(), "no_default_123", "best.pt")
w = EC.detector_warning()
assert "not found" in w and "NELLY_OMNIPARSER_V3_WEIGHTS" in w and "best.pt" in w, w
# a tiny file (broken download) is named as broken
with tempfile.NamedTemporaryFile(suffix=".pt", delete=False) as f:
    f.write(b"x" * 10)
    tiny = f.name
EC.DEFAULT_WEIGHTS["omniparser_v3"] = tiny
assert "looks broken" in EC.detector_warning()
os.environ["NELLY_OMNIPARSER_V3_WEIGHTS"] = tiny
assert "looks broken" in EC.detector_warning()
EC.DEFAULT_WEIGHTS.update(saved)
os.environ.pop("NELLY_OMNIPARSER_V3_WEIGHTS")
os.remove(tiny)
os.remove(path)
for var in ("NELLY_DETECTOR_WEIGHTS", "NELLY_OMNIPARSER_V3_WEIGHTS", "NELLY_DETECTOR_BACKEND"):
    os.environ.pop(var, None)

# 3) the start-up report prints every warning, and never a secret value
EC.free_commit_gb = lambda: 1.0
os.environ.pop("NELLY_DETECTOR_WEIGHTS", None)
os.environ["NELLY_LLM_API_KEY"] = "sk-test-not-a-real-key-0000"
lines = []
EC.print_startup_warnings(out=lines.append)
assert len(lines) == 2 and all(l.startswith("[startup] WARNING") for l in lines), lines
assert not any("sk-test" in l for l in lines)
os.environ.pop("NELLY_LLM_API_KEY")

# 4) vision refuses to start OCR when memory is low (the perceiver is never called)
from vision import vision_adapter as VA                             # noqa: E402
called = []
class _P:
    def perceive_detailed(self, *a, **k):
        called.append(1)
VA._perceiver[0] = _P()
try:
    VA.observe(screenshot=object())
    raise AssertionError("observe ran with low memory")
except MemoryError:
    pass
assert called == [], called
EC.free_commit_gb = lambda: 16.0

# 5) run.py prints the start-up warnings
src = open("run.py", encoding="utf-8").read()
assert "print_startup_warnings" in src

# 6) docs/ENVIRONMENT.md lists every NELLY_* variable the (non-test) code reads
try:
    files = subprocess.run(["git", "ls-files", "*.py"], capture_output=True, text=True, check=True).stdout.split()
except Exception:                                                    # noqa: BLE001
    files = []
files = [f for f in files if not f.startswith("tests/")]
names = set()
for f in files:
    names |= set(re.findall(r'"(NELLY_[A-Z0-9_]+)"', open(f, encoding="utf-8", errors="replace").read()))
doc = open(os.path.join("docs", "ENVIRONMENT.md"), encoding="utf-8").read()
missing = sorted(n for n in names if n not in doc)
assert names and not missing, f"not documented in docs/ENVIRONMENT.md: {missing}"

print("test_env_check OK")
