"""
Test capture: keep every look of a test session in a local folder, to study the runs afterwards.

    NELLY_TEST_CAPTURE_DIR=F:\\nelly's 1st dec test        (off when unset)

One folder per task (<HHMMSS>_<task id>), and per look:
    NN_screen.png        the picture the vision package read
    NN_boxes.png         the same picture with numbered element boxes
    NN_observation.json  the full ScreenObservation (elements with provenance: detector / ocr / uia, OCR lines,
                         window, warnings, timings_ms per vision stage)
    NN_summary.json      what a person needs: vision time per part (win32, uia, detect, ocr, fuse, vlm, total),
                         element counts per source, the decision taken on this look and how long the model took
plus steps.jsonl (one summary per line) for the whole task.

PRIVATE: these files hold screenshots and screen text. The folder must be outside the repository (a path inside
it is refused), and nothing here is ever committed. No key is ever written: the files hold only what the screen
showed and NELLY's own decisions.
"""
import json
import os
import re
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_dirs, _counts = {}, {}
_warned = set()


def _warn_once(msg: str):
    if msg not in _warned:
        _warned.add(msg)
        print(msg)


def capture_dir():
    """The capture folder, or None when capture is off or the folder is inside the repository."""
    raw = os.getenv("NELLY_TEST_CAPTURE_DIR", "").strip().strip('"')
    if not raw:
        return None
    full = os.path.abspath(os.path.expanduser(raw))
    root = os.path.normcase(_ROOT)
    if os.path.normcase(full) == root or os.path.normcase(full).startswith(root + os.sep):
        _warn_once("[capture] NELLY_TEST_CAPTURE_DIR is inside the repository: refused (screenshots are private "
                   "and must never be committed). Use a folder outside it.")
        return None
    _warn_once(f"[capture] saving screenshots, screen text and timings of every look to {full} (private)")
    return full


def _task_dir(base: str, task_id: str) -> str:
    key = str(task_id or "task")
    if key not in _dirs:
        safe = re.sub(r"[^A-Za-z0-9_-]", "", key)[:8] or "task"
        _dirs[key] = os.path.join(base, f"{time.strftime('%H%M%S')}_{safe}")
        os.makedirs(_dirs[key], exist_ok=True)
    return _dirs[key]


def _counts_by_source(elements: list) -> dict:
    out = {}
    for e in elements or []:
        for p in (e.get("provenance") or ["unknown"]):
            out[p] = out.get(p, 0) + 1
    return out


def _decision_view(decision: dict) -> dict:
    if not decision:
        return None
    params = decision.get("params") or {}
    return {"status": decision.get("status"), "action": decision.get("action"),
            "element_id": (decision.get("element") or {}).get("id"), "keys": params.get("keys"),
            "text": params.get("text"), "app": params.get("app"), "seconds": params.get("seconds"),
            "question": params.get("question"), "then": decision.get("then"),
            "why": decision.get("why"), "decider": decision.get("decider")}


def summarize(ctx: dict, observation: dict, task_id: str, node: str, app: str, look_no: int,
              decision: dict = None, decide_seconds: float = None, note: str = None) -> dict:
    obs = observation or {}
    perception = obs.get("perception") or {}
    window = obs.get("window") or ctx.get("window") or {}
    return {
        "look": look_no, "time": time.strftime("%H:%M:%S"), "task_id": task_id, "node": node, "app": app,
        "window_process": window.get("process"),
        "look_seconds": ctx.get("look_seconds"),
        "vision_timings_ms": obs.get("timings_ms"),
        "detector": perception.get("detector") or ctx.get("detector"),
        "ocr_backend": perception.get("ocr_backend"),
        "uia_status": perception.get("uia_status"), "uia_elements": perception.get("uia_element_count"),
        "layers_succeeded": perception.get("layers_succeeded"),
        "elements_total": len(obs.get("elements") or []) or ctx.get("total_elements"),
        "elements_by_source": _counts_by_source(obs.get("elements")),
        "ocr_lines": len(obs.get("ocr_lines") or []),
        "quality": (ctx.get("quality") or {}).get("score"),
        "warnings": list(obs.get("warnings") or ctx.get("warnings") or []),
        "decision": _decision_view(decision), "decide_seconds": decide_seconds, "note": note,
    }


def save_look(task_id: str, node: str, app: str, ctx: dict, decision: dict = None,
              decide_seconds: float = None, note: str = None) -> None:
    """Save one look (best effort: a failure here never stops the run)."""
    base = capture_dir()
    if not base or not isinstance(ctx, dict):
        return
    try:
        d = _task_dir(base, task_id)
        n = _counts[d] = _counts.get(d, 0) + 1
        prefix = os.path.join(d, f"{n:02d}")
        obs_obj, image = _last_observation(ctx.get("screenshot_id"))
        observation = obs_obj.model_dump(mode="json") if obs_obj is not None else None
        if image is not None:
            image.save(prefix + "_screen.png")
            try:
                from nelly_vision.annotate import draw                    # noqa: PLC0415
                draw(image, obs_obj).save(prefix + "_boxes.png")
            except Exception:                                            # noqa: BLE001
                pass
        if observation is not None:
            with open(prefix + "_observation.json", "w", encoding="utf-8") as f:
                json.dump(observation, f, ensure_ascii=False, indent=1)
        summary = summarize(ctx, observation, task_id, node, app, n, decision, decide_seconds, note)
        with open(prefix + "_summary.json", "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)
        with open(os.path.join(d, "steps.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    except Exception as e:                                               # noqa: BLE001
        _warn_once(f"[capture] could not save a look: {type(e).__name__}")


def _last_observation(screenshot_id):
    """(ScreenObservation, PIL image) of the last look, when it is the one with this id; (None, None) otherwise."""
    try:
        from vision import vision_adapter as va                          # noqa: PLC0415
        last = va._last[0] or {}
        if not screenshot_id or last.get("screenshot_id") != screenshot_id:
            return None, None
        perceiver = va._perceiver[0]
        frames = getattr(perceiver, "frames", None) or {}
        return last.get("observation"), frames.get(screenshot_id)
    except Exception:                                                    # noqa: BLE001
        return None, None
