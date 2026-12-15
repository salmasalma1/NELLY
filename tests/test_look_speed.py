import os as _o0; _o0.environ.setdefault("NELLY_DRY_RUN", "1")  # tests never move the real mouse
"""Speed changes in the look (5 Dec 2026 speed audit). Fakes only: no model, no screen, no click.

1. The detector puts PyTorch back to its thread count before each detection (PaddleOCR lowers it to 1).
2. OCR runs beside the detector on ONE long-lived thread; an OCR failure keeps the detector boxes and vice versa;
   NELLY_PARALLEL_VISION=0 runs them one after the other.
"""
import os
import sys
import threading
import time
import types

sys.path.insert(0, ".")
os.environ["NELLY_PERSIST"] = "0"
os.environ.pop("NELLY_LIVE_INPUT", None)
os.environ.pop("NELLY_PARALLEL_VISION", None)
os.environ["NELLY_TEST_CAPTURE_DIR"] = ""        # empty, not unset: llm.py loads .env, which never overrides a set value

try:
    import contracts                                                  # noqa: F401,E402
    from nelly_vision import detector as D                            # noqa: E402
except ImportError:
    print("SKIP test_look_speed.py: the vision package (contracts, nelly_vision) is not installed")
    sys.exit(0)

# ---- 1) detector threads -------------------------------------------------------------------------------------


class FakeTorch:
    def __init__(self, n):
        self.n, self.set_calls = n, []

    def get_num_threads(self):
        return self.n

    def set_num_threads(self, n):
        self.set_calls.append(n)
        self.n = n


os.environ["NELLY_TORCH_THREADS"] = "6"
t = FakeTorch(1)                                                      # what PaddleOCR leaves behind
assert D.ensure_torch_threads(t) == 6 and t.n == 6 and t.set_calls == [6]
assert D.ensure_torch_threads(t) == 6 and t.set_calls == [6]          # already right: not set again
os.environ["NELLY_TORCH_THREADS"] = "nonsense"
assert D.torch_threads() == max(1, (os.cpu_count() or 2) // 2)       # bad value -> physical cores
os.environ.pop("NELLY_TORCH_THREADS")
assert D.torch_threads() >= 1

# ---- 2) detector and OCR in parallel ----------------------------------------------------------------------------
from PIL import Image                                                 # noqa: E402
from nelly_vision.perception import Perceiver                         # noqa: E402
from nelly_vision.types import Detection, OcrLine                     # noqa: E402

DELAY = 0.4


class SlowDetector:
    name = "omniparser_v3"

    def __init__(self, fail=False):
        self.fail = fail

    def detect(self, img):
        time.sleep(DELAY)
        if self.fail:
            raise RuntimeError("detector broke")
        return [Detection(box=(10, 10, 60, 40), score=0.9, label="icon")]


class SlowOcr:
    def __init__(self, fail=False):
        self.fail, self.threads = fail, set()

    def read(self, img):
        self.threads.add(threading.get_ident())
        time.sleep(DELAY)
        if self.fail:
            raise RuntimeError("ocr broke")
        return [OcrLine(text="Send", box=(100, 100, 160, 120), score=0.95)]


def look(perceiver):
    t0 = time.perf_counter()
    res = perceiver.perceive_detailed(Image.new("RGB", (400, 300), "white"), target=None, allow_vlm=False)
    return res.observation, time.perf_counter() - t0


ocr = SlowOcr()
p = Perceiver(detector=SlowDetector(), ocr=ocr)
obs, wall = look(p)
assert wall < DELAY * 1.8, f"detector and OCR should overlap: {wall:.2f}s"
assert "detect_ocr_wall" in obs.timings_ms and obs.timings_ms["ocr"] >= DELAY * 900
assert "omniparser" in obs.perception.layers_succeeded and "ocr" in obs.perception.layers_succeeded
assert any(e.text == "Send" for e in obs.elements), [e.text for e in obs.elements]
look(p)
look(p)
assert len(ocr.threads) == 1 and threading.get_ident() not in ocr.threads, "one long-lived OCR thread, not ours"
p.close()

# OCR fails: detector boxes are kept, the failure is reported
obs, _ = look(Perceiver(detector=SlowDetector(), ocr=SlowOcr(fail=True)))
assert "ocr" not in obs.perception.layers_succeeded and any("OCR failed" in w for w in obs.warnings)
assert obs.elements, "detector boxes must survive an OCR failure"

# detector fails: OCR text is kept
obs, _ = look(Perceiver(detector=SlowDetector(fail=True), ocr=SlowOcr()))
assert "ocr" in obs.perception.layers_succeeded and any(e.text == "Send" for e in obs.elements)

# switched off: one after the other, on the caller's thread
os.environ["NELLY_PARALLEL_VISION"] = "0"
ocr = SlowOcr()
obs, wall = look(Perceiver(detector=SlowDetector(), ocr=ocr))
assert wall >= DELAY * 2 and ocr.threads == {threading.get_ident()} and "detect_ocr_wall" not in obs.timings_ms
os.environ.pop("NELLY_PARALLEL_VISION")

# a detector on CUDA: unset -> one after the other (both models on one GPU slow each other, #105)
from nelly_vision.perception import parallel_vision    # noqa: E402
assert parallel_vision(None) and parallel_vision("cpu") and not parallel_vision("cuda") and not parallel_vision("cuda:0")
cuda_det = SlowDetector()
cuda_det.device = "cuda"
ocr = SlowOcr()
obs, wall = look(Perceiver(detector=cuda_det, ocr=ocr))
assert wall >= DELAY * 2 and ocr.threads == {threading.get_ident()} and "detect_ocr_wall" not in obs.timings_ms

# ...but an explicit NELLY_PARALLEL_VISION=1 still runs them side by side on CUDA
os.environ["NELLY_PARALLEL_VISION"] = "1"
assert parallel_vision("cuda")
cuda_det = SlowDetector()
cuda_det.device = "cuda"
obs, wall = look(Perceiver(detector=cuda_det, ocr=SlowOcr()))
assert wall < DELAY * 2 and "detect_ocr_wall" in obs.timings_ms
os.environ.pop("NELLY_PARALLEL_VISION")
print("ok")
