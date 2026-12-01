"""VLM fallback backend: a vision-capable Qwen model behind an OpenAI-compatible chat API.

Default: `qwen/qwen3.8-27b` on Groq (checked 14 Oct 2026: accepts images, answers Arabic + English,
returns boxes on a 0-1000 grid). The same code talks to a local server (Ollama, vLLM, LM Studio)
serving e.g. Qwen2.5-VL: set qwen_base_url / qwen_model / qwen_box_format. Nothing is downloaded.

Everything the model says is untrusted. Each reply is parsed leniently (code fences, <think>
blocks, Qwen's native [{"bbox_2d": ..., "label": ...}] list) and then validated strictly
(Pydantic: types, ranges, x1 < x2, mark numbers that exist). Invalid replies become "no answer",
never a guess. Measured on our screenshots: Qwen boxes land near the target but tens of pixels
off and sometimes on the wrong element, so perception.py snaps them onto detector / OCR boxes and
the target is chosen by numbered mark (Set-of-Mark), not by raw coordinates.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import time
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator

from .config import VisionConfig
from .geometry import Box

log = logging.getLogger(__name__)


class VlmUnavailable(RuntimeError):
    """The VLM cannot answer now (no key, network, rate limit, server error). Perception keeps the
    fast result and records the reason."""


# ---------------------------------------------------------------- reply validation
class _SelectReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    found: StrictBool          # untrusted output: "yes" / "maybe" are not booleans
    mark: int | None = None
    bbox_2d: tuple[float, float, float, float] | None = None
    description: str = Field("", max_length=300)
    confidence: float = Field(0.5, ge=0.0, le=1.0)   # missing = middling, never "sure"
    reason: str = Field("", max_length=600)

    @field_validator("bbox_2d")
    @classmethod
    def _box(cls, v):
        if v is not None and not (v[0] < v[2] and v[1] < v[3]):
            raise ValueError(f"degenerate box {v}")
        return v


class _VerifyReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    match: StrictBool
    confidence: float = Field(0.5, ge=0.0, le=1.0)
    what: str = Field("", max_length=200)


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore")

    n: int = Field(ge=1)
    text: str = Field("", max_length=300)


class _Items(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[_Item] = Field(default_factory=list, max_length=200)


@dataclass
class VlmSelection:
    """A validated target answer. box is in pixels of the image that was passed in."""
    found: bool
    mark: int | None = None
    box: Box | None = None
    confidence: float = 0.0
    description: str = ""
    reason: str = ""


_THINK = re.compile(r"<think>.*?</think>", re.S)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str):
    """First JSON object / array in a model reply, or None."""
    text = _THINK.sub("", text or "").strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    pairs = sorted((("{", "}"), ("[", "]")), key=lambda p: (text.find(p[0]) == -1, text.find(p[0])))
    for opener, closer in pairs:   # whichever bracket comes first: [{...}] is a list, not its first object
        start = text.find(opener)
        while start != -1:
            depth = 0
            for i in range(start, len(text)):
                if text[i] == opener:
                    depth += 1
                elif text[i] == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[start:i + 1])
                        except json.JSONDecodeError:
                            break
            start = text.find(opener, start + 1)
    return None


def parse_selection(raw: str, n_marks: int, image_size: tuple[int, int], box_format: str) -> VlmSelection:
    """Validate a select-target reply. Anything malformed -> found=False with the reason."""
    data = extract_json(raw)
    if isinstance(data, list):   # Qwen's native grounding format
        data = data[0] if data and isinstance(data[0], dict) else None
        if data is not None:
            data = {"found": "bbox_2d" in data, "bbox_2d": data.get("bbox_2d"),
                    "description": str(data.get("label", ""))}
    if not isinstance(data, dict):
        return VlmSelection(False, reason="unparseable VLM reply")
    if isinstance(data.get("mark"), str) and data["mark"].strip().lstrip("#").isdigit():
        data["mark"] = int(data["mark"].strip().lstrip("#"))
    try:
        r = _SelectReply.model_validate(data)
    except ValidationError as exc:
        return VlmSelection(False, reason=f"invalid VLM reply: {exc.errors()[0]['msg']}")
    mark = r.mark if r.mark is not None and 1 <= r.mark <= n_marks else None
    if r.mark is not None and mark is None:
        log.info("VLM named mark %s of %d: ignored", r.mark, n_marks)
    box = to_pixels(r.bbox_2d, image_size, box_format) if r.bbox_2d else None
    if r.found and mark is None and box is None:
        return VlmSelection(False, reason="VLM said found but gave no valid mark or box")
    return VlmSelection(r.found, mark if r.found else None, box if r.found else None,
                        r.confidence if r.found else 0.0, r.description.strip(), r.reason.strip())


def to_pixels(b, size: tuple[int, int], box_format: str) -> Box | None:
    """Model box -> pixel box in the image the model saw (`size`). None when it falls outside.
    qwen_1000: 0-1000 grid (Qwen3-VL); unit: 0-1; pixels: pixels of the image sent (Qwen2.5-VL)."""
    w, h = size
    grid = {"qwen_1000": (1000.0, 1000.0), "unit": (1.0, 1.0), "pixels": (float(w), float(h))}.get(box_format)
    if grid is None:
        raise ValueError(f"unknown box format {box_format!r}")
    gw, gh = grid
    x1, y1, x2, y2 = (float(v) for v in b)
    if min(x1, y1) < 0 or x2 > gw * 1.01 or y2 > gh * 1.01:   # 1 % slack for rounding
        return None
    x2, y2 = min(x2, gw), min(y2, gh)
    return x1 * w / gw, y1 * h / gh, x2 * w / gw, y2 * h / gh


@dataclass
class VlmVerification:
    """Validated answer to "is the outlined element the target?"."""
    match: bool
    confidence: float = 0.0
    what: str = ""
    reason: str = ""


def parse_verification(raw: str) -> VlmVerification:
    data = extract_json(raw)
    if not isinstance(data, dict):
        return VlmVerification(False, reason="unparseable VLM reply")
    try:
        r = _VerifyReply.model_validate(data)
    except ValidationError as exc:
        return VlmVerification(False, reason=f"invalid VLM reply: {exc.errors()[0]['msg']}")
    return VlmVerification(r.match, r.confidence if r.match else 0.0, r.what.strip())


def element_crop(image: Image.Image, box: Box, min_side: int = 320) -> Image.Image:
    """The element outlined in red with context around it, upscaled so small icons stay legible."""
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    px, py = max(48.0, 1.5 * bw), max(48.0, 1.5 * bh)
    crop_box = (max(0, int(x1 - px)), max(0, int(y1 - py)),
                min(image.width, int(x2 + px)), min(image.height, int(y2 + py)))
    crop = image.convert("RGB").crop(crop_box)
    d = ImageDraw.Draw(crop)
    d.rectangle((x1 - crop_box[0] - 2, y1 - crop_box[1] - 2, x2 - crop_box[0] + 2, y2 - crop_box[1] + 2),
                outline=(255, 0, 40), width=3)
    scale = max(1.0, min_side / max(1, min(crop.size)))
    if scale > 1:
        crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
    return crop


# ---------------------------------------------------------------- transport
class ChatClient:
    """Minimal OpenAI-compatible /chat/completions client (httpx) with rate-limit handling."""

    def __init__(self, cfg: VisionConfig, http=None, sleep=time.sleep):
        import httpx

        self.cfg, self.sleep = cfg, sleep
        self.base_url = cfg.qwen_base_url.rstrip("/")
        self.api_key = os.getenv(cfg.qwen_api_key_env, "") if cfg.qwen_api_key_env else ""
        self.http = http or httpx.Client(timeout=cfg.qwen_timeout_s)
        self.local = bool(re.match(r"https?://(localhost|127\.0\.0\.1|\[::1\])", self.base_url))
        self.blocked_until = 0.0   # circuit breaker: quota exhausted, do not call before this time
        self.blocked_reason = ""
        self.clock = time.time

    def complete(self, messages: list[dict], *, max_tokens: int, json_mode: bool = True) -> str:
        if not self.api_key and not self.local:
            raise VlmUnavailable(f"no API key: set the {self.cfg.qwen_api_key_env} environment variable")
        if self.clock() < self.blocked_until:   # no request while a long rate limit is known to be active
            raise VlmUnavailable(f"rate limited: {self.blocked_reason} "
                                 f"(retry in {self.blocked_until - self.clock():.0f} s, no request sent)")
        body = {"model": self.cfg.qwen_model, "messages": messages, "temperature": 0,
                "max_completion_tokens": max_tokens}
        if self.cfg.qwen_reasoning_effort:
            body["reasoning_effort"] = self.cfg.qwen_reasoning_effort
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        last = ""
        for attempt in range(self.cfg.qwen_max_retries + 1):
            try:
                r = self.http.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
            except Exception as exc:   # network / timeout
                last = f"{type(exc).__name__}"
                continue
            if r.status_code == 200:
                try:
                    return r.json()["choices"][0]["message"]["content"] or ""
                except (KeyError, IndexError, ValueError, TypeError):
                    raise VlmUnavailable("malformed API response") from None
            last = f"HTTP {r.status_code}"
            if r.status_code == 429:
                wait = _retry_after(r)
                kind = _limit_kind(r)
                if wait is None or wait > self.cfg.qwen_max_wait_s or attempt == self.cfg.qwen_max_retries:
                    if wait is not None and wait > self.cfg.qwen_max_wait_s:   # e.g. tokens per day: stop calling
                        self.blocked_until, self.blocked_reason = self.clock() + wait, kind
                    raise VlmUnavailable(f"rate limited: {kind} (retry in {wait if wait is not None else '?'} s)")
                self.sleep(wait)
            elif r.status_code == 400 and json_mode and "response_format" in r.text:
                body.pop("response_format", None)   # server without JSON mode: rely on the prompt
            elif r.status_code < 500:
                raise VlmUnavailable(f"{last}: {r.text[:200]}")
        raise VlmUnavailable(f"VLM request failed: {last}")


def _retry_after(r) -> float | None:
    v = r.headers.get("retry-after")
    try:
        if v is not None:
            return float(v)
    except ValueError:
        pass
    m = re.search(r"try again in ((?:[\d.]+h)?(?:[\d.]+m(?!s))?(?:[\d.]+(?:ms|s))?)", r.text)
    if m and m.group(1):
        total = 0.0
        for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", m.group(1)):
            total += float(num) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
        return total
    return None


def _limit_kind(r) -> str:
    """Which limit was hit, from the provider's message (e.g. 'tokens per day (TPD)'); no account ids."""
    m = re.search(r"on ([a-z ]+ per (?:minute|day|hour)(?: \(\w+\))?)", r.text)
    return m.group(1) if m else "unknown limit"


# ---------------------------------------------------------------- images
def encode_image(img: Image.Image, max_side: int, quality: int) -> tuple[str, tuple[int, int]]:
    """JPEG data URL of a downscaled copy, plus the size actually sent."""
    s = img.convert("RGB")
    if max(s.size) > max_side:
        s = s.copy()
        s.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    s.save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), s.size


def _font(size: int):
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:
        return ImageFont.load_default()


def draw_marks(img: Image.Image, marks: list[tuple[int, Box]]) -> Image.Image:
    """Numbered boxes (Set-of-Mark) so the model can answer with a number instead of coordinates."""
    out = img.convert("RGB").copy()
    d = ImageDraw.Draw(out)
    font = _font(max(12, out.width // 110))
    for n, b in marks:
        d.rectangle(b, outline=(255, 0, 80), width=2)
        tag = str(n)
        tw = d.textlength(tag, font=font)
        y = max(0, b[1] - font.size - 2)
        d.rectangle((b[0], y, b[0] + tw + 4, y + font.size + 2), fill=(255, 0, 80))
        d.text((b[0] + 2, y), tag, fill="white", font=font)
    return out


def contact_sheet(crops: list[Image.Image], tile: int = 96, cols: int = 8, wide: bool = False) -> Image.Image:
    """Numbered tiles in one image, so N crops cost one request."""
    font = _font(14)
    if wide:   # text lines: stacked rows, height 40
        rows = []
        for c in crops:
            c = c.convert("RGB")
            s = 40 / max(1, c.height)
            rows.append(c.resize((max(1, min(640, int(c.width * s))), 40)))
        sheet = Image.new("RGB", (680, 48 * len(rows)), "white")
        d = ImageDraw.Draw(sheet)
        for i, r in enumerate(rows):
            sheet.paste(r, (36, 48 * i + 4))
            d.text((4, 48 * i + 14), str(i + 1), fill=(255, 0, 80), font=font)
        return sheet
    n_rows = (len(crops) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tile + 8), n_rows * (tile + 24)), "white")
    d = ImageDraw.Draw(sheet)
    for i, c in enumerate(crops):
        c = c.convert("RGB")
        c.thumbnail((tile, tile))
        x, y = (i % cols) * (tile + 8) + 4, (i // cols) * (tile + 24) + 20
        sheet.paste(c, (x, y))
        d.text((x, y - 18), str(i + 1), fill=(255, 0, 80), font=font)
    return sheet


# ---------------------------------------------------------------- the backend
SELECT_SYSTEM = (
    "You locate one UI element on a Windows screenshot for a desktop agent. UI text may be Arabic or "
    "English. Candidate elements are outlined and numbered in the image and listed with their text. "
    "Reply with one JSON object only: "
    '{"found": true|false, "mark": <candidate number or null>, "bbox_2d": [x1,y1,x2,y2] or null, '
    '"description": "<what the element is, keep its visible text in its original language>", '
    '"confidence": <0.0-1.0>, "reason": "<short>"}. '
    "bbox_2d uses a 0-1000 grid over the whole image. Prefer a mark when one fits. "
    "If the element is not clearly visible, answer found=false, mark=null, bbox_2d=null. Never guess."
)
CAPTION_SYSTEM = (
    "Each numbered tile is a crop of a Windows UI element (often an icon). For every tile give a short "
    "description (max 6 words) of what it is or does, e.g. 'settings gear icon', 'close window button'. "
    'Reply with JSON only: {"items": [{"n": 1, "text": "..."}, ...]}.'
)
VERIFY_SYSTEM = (
    "You check a desktop agent's choice. The image is a zoomed crop of a Windows screen; one UI element is "
    "outlined in red. UI text may be Arabic or English. Decide whether the OUTLINED element itself is the "
    "requested target (not a neighbouring element). Reply with JSON only: "
    '{"match": true|false, "confidence": <0.0-1.0>, "what": "<what the outlined element is>"}. '
    "If unsure, answer match=false."
)
READ_SYSTEM = (
    "Each numbered row is a crop of UI text, Arabic or English. Transcribe the text of every row exactly, "
    "in its original language and script; use an empty string when there is no readable text. "
    'Reply with JSON only: {"items": [{"n": 1, "text": "..."}, ...]}.'
)


class QwenVlm:
    """Implements the types.Vlm protocol plus select_target() (preferred by perception)."""

    def __init__(self, config: VisionConfig, client: ChatClient | None = None):
        self.cfg = config
        self.client = client or ChatClient(config)
        self.backend_name = "qwen-openai-compatible"
        self.model_name = config.qwen_model
        self.can_ground = True
        self.is_remote = not self.client.local
        self.calls = 0

    def _ask(self, system: str, text: str, image: Image.Image, max_tokens: int,
             max_side: int | None = None) -> tuple[str, tuple[int, int]]:
        url, sent = encode_image(image, max_side or self.cfg.qwen_max_image_side, self.cfg.qwen_jpeg_quality)
        self.calls += 1
        raw = self.client.complete([
            {"role": "system", "content": system},
            {"role": "user", "content": [{"type": "text", "text": text},
                                         {"type": "image_url", "image_url": {"url": url}}]}],
            max_tokens=max_tokens)
        return raw, sent

    def ask(self, system: str, text: str, image: Image.Image, max_tokens: int = 200) -> str:
        """One image + prompt -> raw reply (same client, key handling and rate limits as perception).
        Callers must validate the reply themselves; used by tools/audit_annotations.py."""
        return self._ask(system, text, image, max_tokens)[0]

    def select_target(self, image: Image.Image, target: str, marks: list[tuple[int, Box, str]] | None = None,
                      context: str = "") -> VlmSelection:
        """Which numbered candidate (or where) is `target`? Boxes come back in `image` pixels."""
        marks = marks or []
        shown = draw_marks(image, [(n, b) for n, b, _ in marks]) if marks and self.cfg.vlm_draw_marks else image
        # only the marks given a label are listed (perception lists the most target-relevant texts); the
        # others (icons, unrelated text) are numbered in the image only: the listing dominates the token cost
        listing = "\n".join(f"{n}: {label[:40]!r}" for n, _, label in marks if label) or "(none listed)"
        text = f"Target: {target}\n" + (f"Context: {context}\n" if context else "") + \
               (f"{len(marks)} numbered candidates in the image; OCR text of some of them:\n{listing}" if marks
                else "No candidates: give bbox_2d if visible.")
        raw, sent = self._ask(SELECT_SYSTEM, text, shown, 400, self.cfg.qwen_select_image_side)
        sel = parse_selection(raw, len(marks), sent, self.cfg.qwen_box_format)
        if sel.box is not None:   # back from the downscaled copy to `image` pixels
            fx, fy = image.width / sent[0], image.height / sent[1]
            sel.box = (sel.box[0] * fx, sel.box[1] * fy, sel.box[2] * fx, sel.box[3] * fy)
        return sel

    def verify_target(self, image: Image.Image, box: Box, target: str) -> VlmVerification:
        """Second, independent check of a selection: is the element at `box` (pixels of `image`) the target?"""
        raw, _ = self._ask(VERIFY_SYSTEM, f"Target: {target}", element_crop(image, box), 120)
        return parse_verification(raw)

    def ground(self, image: Image.Image, phrase: str) -> list[Box]:
        sel = self.select_target(image, phrase)
        return [sel.box] if sel.found and sel.box else []

    def _items(self, system: str, sheet: Image.Image, n: int, prompt: str) -> list[str]:
        raw, _ = self._ask(system, prompt, sheet, 40 * n + 64)
        data = extract_json(raw)
        try:
            items = _Items.model_validate(data if isinstance(data, dict) else {"items": data or []}).items
        except ValidationError:
            return [""] * n
        out = [""] * n
        for it in items:
            if 1 <= it.n <= n:
                out[it.n - 1] = it.text.strip()
        return out

    def caption(self, crops: list[Image.Image]) -> list[str]:
        if not crops:
            return []
        return self._items(CAPTION_SYSTEM, contact_sheet(crops), len(crops), f"{len(crops)} tiles.")

    def read_text(self, crops: list[Image.Image]) -> list[str]:
        if not crops:
            return []
        return self._items(READ_SYSTEM, contact_sheet(crops, wide=True), len(crops), f"{len(crops)} rows.")
