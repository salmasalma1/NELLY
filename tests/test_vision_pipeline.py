"""The vision pipeline end to end on a drawn window: real torch inference, real decoding and NMS, fusion, grounding,
quality gate, the structured observation and the click point.

Two parts are stand-ins, because their files are not in git: the detector WEIGHTS (a tiny TorchScript model with the real
model's input and output layout, which finds solid blue areas) and the text READER (it returns the text that was drawn).
So this proves the code around the models, NOT that best.pt or PaddleOCR read a real screen correctly."""
import os
import sys
import tempfile
import time
sys.path.insert(0, ".")
try:
    import torch
    import torchvision                                                  # noqa: F401
    from nelly_vision import CoordinateManager, Perceiver, TargetRejected
    from nelly_vision.config import VisionConfig
    from nelly_vision.detector import OmniParserV3Detector
except ImportError as e:
    print(f"SKIP test_vision_pipeline.py: {e.name or e} is not installed")
    sys.exit(0)
from pathlib import Path                                                # noqa: E402
from PIL import Image, ImageDraw                                        # noqa: E402
from contracts import ScreenInfo, ScreenObservation, WindowInfo         # noqa: E402
from nelly_vision.coordinates import MonitorInfo, WindowState           # noqa: E402
from nelly_vision.types import OcrLine                                  # noqa: E402
from vision.adapter import normalize                                    # noqa: E402
from vision.target_guard import check_target                            # noqa: E402
from vision.validate import validate_observation                        # noqa: E402


class BlueAreas(torch.nn.Module):
    """Same contract as the real detector: 1x3x1280x1280 in, (class logits, left/top/right/bottom) at strides 8, 16, 32
    out. A cell inside a solid blue area reports the distances to the area's edges."""

    def forward(self, x: torch.Tensor):
        blue = ((x[0, 2] > 0.7) & (x[0, 0] < 0.3)).float()
        out = []
        for s in (8, 16, 32):
            mid = blue[s // 2::s, s // 2::s]
            h, w = mid.shape
            ltrb = torch.zeros(4, h, w, device=x.device)
            logits = torch.full((h, w), -9.0, device=x.device)
            for c in torch.nonzero(mid):
                y, z = int(c[0]), int(c[1])
                cy, cx = y * s + s // 2, z * s + s // 2
                row, col = blue[cy], blue[:, cx]
                left = int(torch.flip(row[:cx + 1], [0]).cumprod(0).sum())
                right, down = int(row[cx:].cumprod(0).sum()), int(col[cy:].cumprod(0).sum())
                up = int(torch.flip(col[:cy + 1], [0]).cumprod(0).sum())
                ltrb[:, y, z] = torch.tensor([left, up, right, down], device=x.device).float() / s
                logits[y, z] = 3.0
            out.append(logits[None, None])
            out.append(ltrb[None])
        return out[0], out[1], out[2], out[3], out[4], out[5]


# 1) a 1600x900 screen with a window at (200, 100) that holds two blue buttons and a title
W, H, WIN = 1600, 900, (200, 100, 1200, 700)
SAVE, CANCEL = (300, 500, 480, 560), (600, 500, 780, 560)
img = Image.new("RGB", (W, H), (60, 60, 60))
d = ImageDraw.Draw(img)
d.rectangle(WIN, fill="white")
for b in (SAVE, CANCEL):
    d.rectangle(b, fill=(0, 60, 240))
TEXTS = [((360, 518, 420, 542), "Save", .97), ((650, 518, 730, 542), "Cancel", .96), ((240, 130, 420, 160), "Untitled note", .98)]


class Reader:
    def read(self, image):
        assert image.size == (W, H)
        return [OcrLine(box=tuple(map(float, b)), text=t, score=s) for b, t, s in TEXTS]


# 2) detector: load from disk and run. Boxes must come back in the picture's own pixels
weights = os.path.join(tempfile.mkdtemp(prefix="nelly_w_"), "standin.pt")
torch.jit.script(BlueAreas()).save(weights)
cfg = VisionConfig(device="cpu", omniparser_v3_weights=Path(weights), uia_enabled=False, vlm_enabled=False)
detector = OmniParserV3Detector(cfg)
found = sorted((x.box for x in detector.detect(img)), key=lambda b: b[0])
assert len(found) == 2, f"two buttons, after NMS over three scales: {found}"
for box, want in zip(found, (SAVE, CANCEL)):
    assert all(abs(a - b) <= 3 for a, b in zip(box, want)), (box, want)
assert detector.detect(Image.new("RGB", (W, H), "white")) == []

# 3) fusion and grounding
window = WindowInfo(hwnd=7, title="Untitled", process="notepad.exe", bounds=WIN, dpi_scale=1.0, foreground=True)
screen = ScreenInfo(w=W, h=H, left=0, top=0, frame="monitor", dpi_scale=1.0, monitor_index=1)


def look(target=None, reader=None, det=detector, picture=img):
    from datetime import datetime, timezone
    p = Perceiver(cfg, detector=det, ocr=reader or Reader())
    try:
        s = screen.model_copy(update={"captured_at": datetime.now(timezone.utc)})
        return p.perceive_detailed(picture, target=target, screen=s, window=window, allow_vlm=False, source="live_capture")
    finally:
        p.close()


res = look("Save")
obs = res.observation
save = [e for e in obs.elements if "Save" in (e.text or "")]
assert len(save) == 1 and save[0].clickable and {"detector", "ocr"} <= set(save[0].provenance), obs.elements
assert res.grounding.status == "grounded" and res.grounding.element_id == save[0].id, res.grounding
assert look("Print").grounding.status != "grounded", "a target that is not there is not invented"

# 4) structured output: valid against the contract, survives JSON, and is what the worker reads
data = obs.model_dump(mode="json")
assert ScreenObservation.model_validate(data).screenshot_id == obs.screenshot_id
ok, errors = validate_observation(data)
assert ok, errors
ctx = normalize(data, target="Save")
assert not ctx["needs_review"] and ctx["quality"]["clear"] and ctx["elements"][0]["text"] == "Save", ctx["quality"]

# 5) quality gate: an unreadable look and a missing detector both stop the worker


class Blind:
    def read(self, image):
        return []


class Broken:
    name = "omniparser_v3"

    def detect(self, image):
        raise RuntimeError("CUDA error: no kernel image is available for execution on the device")


blank = normalize(look(reader=Blind(), picture=Image.new("RGB", (W, H), "white")).observation.model_dump(mode="json"))
assert blank["needs_review"] and not blank["quality"]["clear"], blank["quality"]
try:
    broken = normalize(look(det=Broken()).observation.model_dump(mode="json"))
    assert "kernel image" in str(broken["error"]) + str(broken["warnings"]), "a detector failure must be visible"
except RuntimeError as e:
    assert "kernel image" in str(e)

# 6) click point: inside the button, follows a moved window, refused when stale, resized, covered or outside
MON = [MonitorInfo(index=1, bounds=(0, 0, W, H), work_area=(0, 0, W, H), dpi_scale=1.0, primary=True)]


def point(bounds=WIN, owner=7, age=0.0):
    return CoordinateManager(monitors=lambda: MON, window_state=lambda h: WindowState(bounds=bounds, minimized=False),
                             window_at=lambda x, y: owner, awareness=lambda: "per_monitor_v2").resolve_target_point(
        obs, save[0].id, now=time.time() + age).xy


x, y = point()
assert SAVE[0] < x < SAVE[2] and SAVE[1] < y < SAVE[3] and abs(x - 390) <= 4 and abs(y - 530) <= 4, (x, y)
moved = point(bounds=tuple(v + d for v, d in zip(WIN, (50, 30, 50, 30))))
assert moved == (x + 50, y + 30), moved
for kw, code in ((dict(age=60), "stale"), (dict(bounds=(200, 100, 1300, 700)), "window_resized"), (dict(owner=99), "occluded")):
    try:
        point(**kw)
        raise AssertionError(f"{code} was accepted")
    except TargetRejected as e:
        assert e.code == code, (e.code, code)
element = next(e for e in ctx["all_elements"] if e["id"] == save[0].id)
assert check_target(element, ctx, "Notepad", live=True)[0]
assert not check_target(element, ctx, "Paint", live=True)[0], "the same element, but another app was named"
print("OK")
