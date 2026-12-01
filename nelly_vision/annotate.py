"""Draw numbered element boxes on a screenshot (debugging, and the base for Set-of-Mark in P3).
Green = fast path, orange = VLM, red outline = below the confidence gate."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from contracts.perception import ScreenObservation

COLORS = {"fast": (46, 160, 67), "vlm": (230, 126, 34)}
LOW = (215, 58, 73)


def draw(image: Image.Image, obs: ScreenObservation, gate: float = 0.75, highlight: set[str] | None = None,
         show_ids: bool = True) -> Image.Image:
    img = image.convert("RGB").copy()
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", max(11, img.width // 140))
    except OSError:
        font = ImageFont.load_default()
    for e in obs.elements:
        x1, y1, x2, y2 = e.bbox_norm
        box = (x1 * img.width, y1 * img.height, x2 * img.width, y2 * img.height)
        color = COLORS.get(e.source, COLORS["fast"])
        width = 4 if highlight and e.id in highlight else 2
        d.rectangle(box, outline=LOW if e.confidence < gate else color, width=width)
        if show_ids:
            tag = e.id[1:]
            tw = d.textlength(tag, font=font)
            d.rectangle((box[0], box[1] - font.size - 2, box[0] + tw + 4, box[1]), fill=color)
            d.text((box[0] + 2, box[1] - font.size - 2), tag, fill="white", font=font)
    return img
