"""The vision package's ScreenObservation 0.4 is accepted next to 0.3; its extra optional fields change nothing we rely on."""
import sys
sys.path.insert(0, ".")
from vision.validate import supported_version, validate_observation   # noqa: E402
from vision.adapter import to_prompt                                  # noqa: E402

for v in ("0.3", "0.4", "0.4.1"):
    assert supported_version(v), v
for v in ("0.2", "0.30", "0.5", "", None, "1.0"):
    assert not supported_version(v), v

EL = {"id": "e1", "type": "button", "text": "Save", "bbox_norm": [0.1, 0.1, 0.2, 0.2], "confidence": 0.9,
      "clickable": True}
obs4 = {"schema_version": "0.4", "screenshot_id": "s1",
        "elements": [{**EL, "provenance": "uia", "automation_id": "1", "control_type": "Button",
                      "uia_enabled": True, "uia_offscreen": False}],
        "window": {"title": "Save as", "pid": 42, "root_owner_hwnd": 7, "foreground": True},
        "meta": {"layers_attempted": ["uia", "detector", "ocr"], "uia_status": "ok",
                 "grounding_method": "uia_match"}}
ok, errs = validate_observation(obs4)
assert ok, errs
ok, errs = validate_observation({**obs4, "schema_version": "0.5"})
assert not ok and "0.5" in errs[0], errs
ok, errs = validate_observation({**obs4, "elements": [EL, dict(EL)]})        # duplicate ids still refused
assert not ok and any("duplicate" in e for e in errs), errs

# the prompt the model sees is built the same way from a 0.4 screen
ctx = {"app": "Notepad", "window_title": "Save as", "elements": obs4["elements"], "total_elements": 1,
       "quality": {"score": 0.9}, "needs_review": False, "detector": "omniparser_v3"}
assert "e1" in to_prompt(ctx) and "Save" in to_prompt(ctx)
print("test_schema_04 OK")
