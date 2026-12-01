"""Vision-side changes taken from the vision package (adapted): OCR backend switch (inline default, the OCR worker on request),
UIA control types give a kind to boxes of a single-class detector, disabled controls are never usable, Arabic
words match, malformed observations never crash, failed perception layers are reported. Fakes only."""
import os
import sys
import types
sys.path.insert(0, ".")
from vision import adapter as A, vision_adapter as VA                   # noqa: E402

# 1) OCR backend: inline by default, the OCR worker on request, anything else is an error
os.environ.pop("NELLY_OCR_BACKEND", None)
assert VA.ocr_backend() == "inline"
for raw, want in (("process", "process"), ("subprocess", "process"), ("inprocess", "inline"),
                  ("paddle", "inline"), (" INLINE ", "inline")):
    os.environ["NELLY_OCR_BACKEND"] = raw
    assert VA.ocr_backend() == want, raw
os.environ["NELLY_OCR_BACKEND"] = "gpu-magic"
try:
    VA.ocr_backend()
    raise AssertionError("bad backend accepted")
except ValueError:
    pass
assert VA.ocr_worker_status()["backend"] == "invalid"
os.environ.pop("NELLY_OCR_BACKEND")
assert VA.ocr_worker_status() == {"backend": "inline", "started": False, "running": False, "pid": None}
os.environ["NELLY_OCR_REQUEST_TIMEOUT"] = "nan"
assert VA._timeout_env("NELLY_OCR_REQUEST_TIMEOUT", 60.0) == 60.0
os.environ.pop("NELLY_OCR_REQUEST_TIMEOUT")
VA.shutdown()                                                            # safe when vision was never used

# the worker owner starts once, restarts a stopped worker on the NEXT read, closes cleanly (fake the vision package engine)
events = []
class FakeEngine:
    def __init__(self, **kw):
        events.append(("start", kw["device"])); self.is_running = True
    def read(self, image):
        events.append(("read", image)); return ["ocr"]
    def restart(self):
        events.append("restart"); self.is_running = True
    def close(self):
        events.append("close")
sys.modules["nelly_vision"] = types.ModuleType("nelly_vision")
sys.modules["nelly_vision.ocr_process"] = types.SimpleNamespace(SubprocessOcrEngine=FakeEngine)
VA._ensure_memory_for_ocr_start = lambda: events.append("memcheck")
eng = VA._LazySubprocessOcrEngine(types.SimpleNamespace(ocr_langs=("en", "ar")))
assert events == [] and eng.languages == ("en", "ar")                    # nothing starts at construction
eng.read("img1"); eng.read("img2")
assert events == ["memcheck", ("start", "cuda"), ("read", "img1"), ("read", "img2")], events
eng._engine.is_running = False
eng.read("img3")
assert events[-3:] == ["memcheck", "restart", ("read", "img3")], events
eng.close()
assert events[-1] == "close" and eng._engine is None
del sys.modules["nelly_vision"], sys.modules["nelly_vision.ocr_process"]

# 2) kinds: the vision package's type when specific, else Windows' UIA control type
icon = {"id": "e1", "type": "icon", "text": "", "bbox_norm": [0.1, 0.1, 0.2, 0.2], "confidence": 0.9,
        "clickable": None}
assert A.element_kind(icon) == "icon" and not A.is_usable(icon)          # unknown box: not tried blindly
assert A.element_kind({**icon, "control_type": "Button"}) == "button" and A.is_usable({**icon, "control_type": "Button"})
assert A.element_kind({**icon, "control_type": "ButtonControl"}) == "button"
assert A.element_kind({**icon, "type": "other", "control_type": "Edit"}) == "input"
assert A.element_kind({**icon, "type": "button", "control_type": "Edit"}) == "button"   # The vision package's specific type wins
# disabled controls are never usable, even when marked clickable
assert not A.is_usable({**icon, "clickable": True, "uia_enabled": False})
assert A.is_usable({**icon, "clickable": True, "uia_enabled": True})

# 3) Arabic words match, with letter variants and the leading action word removed
assert A.target_words("اضغط على حفظ") == {"حفظ"}
assert A.matches_target({"text": "حفظ الملف"}, "اضغط حفظ")
assert A.tokens("أدخل") == A.tokens("ادخل")
assert A.target_words("click Save") == {"save"}                          # English unchanged

# 4) malformed observations never crash; failed layers are reported; UIA facts reach the prompt only when given
bad = {"schema_version": "0.4", "screenshot_id": "s", "elements": [icon, "junk", {**icon, "id": "e2",
       "confidence": "high", "control_type": "Button", "uia_has_keyboard_focus": True}],
       "warnings": "not a list", "window": "nope", "perception": {"detector": "omniparser_v3",
       "layers_attempted": ["uia", "detector", "ocr"], "layers_succeeded": ["detector"],
       "layer_errors": {"uia": "COM error", "ocr": "worker timeout"}}}
ctx = A.normalize(bad, target="Save")
assert ctx["total_elements"] == 2 and ctx["window"] is None and ctx["warnings"] == []
assert ctx["error"].startswith("partial_perception_failure") and "uia=COM error" in ctx["error"]
assert ctx["perception_layers"]["succeeded"] == ["detector"]
p = A.to_prompt(ctx)
assert "layers: ran=['detector']" in p and "errors=['ocr', 'uia']" in p
assert "e2 button" in p and "control=Button" in p and "focused" in p      # kind from UIA, facts shown
assert "e1 icon" in p and "control=" not in p.split("e1 icon")[1].split("\n")[0]
assert "nothing_usable_on_screen" in A.assess_quality({"window": {"x": 1}}, [icon])["reasons"]   # #8 kept
assert A.assess_quality(None, None)["score"] == 0.0
print("test_vision_side OK")
