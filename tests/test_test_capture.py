"""Test capture (NELLY_TEST_CAPTURE_DIR): off by default, refused inside the repository, and with a folder outside it
every look gets its picture, observation, timings summary and decision. Fakes only: no screen, no model."""
import json
import os
import sys
import tempfile
import types
sys.path.insert(0, ".")
os.environ.pop("NELLY_TEST_CAPTURE_DIR", None)
from gateway import test_capture as tc                             # noqa: E402

assert tc.capture_dir() is None                                     # off by default
os.environ["NELLY_TEST_CAPTURE_DIR"] = os.path.join(os.getcwd(), "runs", "caps")
assert tc.capture_dir() is None                                     # inside the repo: refused

out = tempfile.mkdtemp()
os.environ["NELLY_TEST_CAPTURE_DIR"] = os.path.join(out, "nelly's 1st dec test")
assert tc.capture_dir().endswith("nelly's 1st dec test")

OBS = {"screenshot_id": "s1", "timings_ms": {"uia": 120.0, "detect": 900.0, "ocr": 17000.0, "total": 18500.0},
       "elements": [{"id": "e1", "provenance": ["detector", "ocr"]}, {"id": "e2", "provenance": ["uia"]}],
       "ocr_lines": [{"text": "general"}], "window": {"process": "Discord.exe"},
       "perception": {"detector": "omniparser_v3", "uia_status": "available", "uia_element_count": 1}, "warnings": []}
obs_obj = types.SimpleNamespace(model_dump=lambda mode="json": OBS)
image = None
try:
    from PIL import Image
    image = Image.new("RGB", (40, 30))
except Exception:                                                    # noqa: BLE001
    pass
from vision import vision_adapter as va                              # noqa: E402
va._last[0] = {"observation": obs_obj, "screenshot_id": "s1"}
va._perceiver[0] = types.SimpleNamespace(frames={"s1": image} if image is not None else {})

ctx = {"screenshot_id": "s1", "look_seconds": 19.2, "quality": {"score": .9}}
decision = {"status": "ok", "action": "press", "params": {"keys": ["ctrl", "k"]}, "why": "quick switcher",
            "decider": "llm"}
tc.save_look("abcdef123456", "Discord: open the server", "Discord", ctx, decision, decide_seconds=4.1)
tc.save_look("abcdef123456", "Discord: open the server", "Discord", {"screenshot_id": "other"}, note="wrong window")

d = tc._dirs["abcdef123456"]
files = sorted(os.listdir(d))
assert "01_summary.json" in files and "01_observation.json" in files and "steps.jsonl" in files, files
if image is not None:
    assert "01_screen.png" in files, files
assert "02_summary.json" in files and "02_screen.png" not in files            # not the last look: no picture
s = json.load(open(os.path.join(d, "01_summary.json"), encoding="utf-8"))
assert s["vision_timings_ms"]["ocr"] == 17000.0 and s["elements_by_source"] == {"detector": 1, "ocr": 1, "uia": 1}
assert s["decision"]["keys"] == ["ctrl", "k"] and s["decide_seconds"] == 4.1 and s["uia_status"] == "available"
assert len(open(os.path.join(d, "steps.jsonl"), encoding="utf-8").read().splitlines()) == 2
print("ok")
