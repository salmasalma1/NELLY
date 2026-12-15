"""Persistent, offline-only PaddleOCR subprocess endpoint.

Protocol: one UTF-8 JSON object per line on stdin/stdout. Images are PNG bytes
encoded as base64; responses carry the matching request ID. Stderr is reserved
for diagnostics. ``--test-fake`` enables a fixed fake engine for protocol tests.

Run with the OCR interpreter from the workspace root::

    .venv_ocr\\Scripts\\python.exe -m nelly_vision.ocr_worker
"""
from __future__ import annotations

import argparse
import base64
import binascii
import io
import json
import logging
import os
import socket
import sys
import traceback
from pathlib import Path
from typing import Any, TextIO

MAX_FRAME_BYTES = 128 * 1024 * 1024
REQUIRED_MODEL_FILES = ("inference.pdiparams", "inference.json", "inference.yml")


class WorkerProtocolError(ValueError):
    """A malformed or unsupported worker protocol message."""


class OfflineModelError(RuntimeError):
    """The required local OCR model files are unavailable or incomplete."""


def _configure_stdio_utf8() -> None:
    """Make the worker's stdin/stdout JSON protocol UTF-8 on Windows and elsewhere.

    Windows may otherwise select the active ANSI code page (for example cp1252)
    when stdout is redirected to a pipe. OCR text can contain any Unicode script,
    so the protocol stream must not depend on the parent's console code page.
    """
    for name, errors in (("stdin", "strict"), ("stdout", "strict"),
                         ("stderr", "backslashreplace")):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors=errors)
            continue
        encoding = getattr(stream, "encoding", None)
        if not isinstance(encoding, str) or encoding.replace("-", "").lower() != "utf8":
            raise RuntimeError(f"cannot configure {name} as UTF-8; current encoding={encoding!r}")


def _json_line(stream: TextIO, message: dict[str, Any]) -> None:
    data = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(data.encode("utf-8")) > MAX_FRAME_BYTES:
        raise WorkerProtocolError("response frame exceeds configured maximum")
    stream.write(data + "\n")
    stream.flush()


def _read_line(stream: TextIO) -> dict[str, Any] | None:
    line = stream.readline(MAX_FRAME_BYTES + 1)
    if line == "":
        return None
    if len(line.encode("utf-8")) > MAX_FRAME_BYTES or not line.endswith("\n"):
        raise WorkerProtocolError("request frame is oversized or missing newline terminator")
    try:
        value = json.loads(line)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise WorkerProtocolError("request is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise WorkerProtocolError("request frame must be a JSON object")
    return value


def _image_from_request(request: dict[str, Any]):
    from PIL import Image

    encoded = request.get("image_png_b64")
    if not isinstance(encoded, str):
        raise WorkerProtocolError("image_png_b64 must be a string")
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw)) as opened:
            opened.load()
            return opened.convert("RGB")
    except (binascii.Error, OSError, ValueError) as exc:
        raise WorkerProtocolError("image payload is not a valid PNG image") from exc


def _line_to_json(line: Any) -> dict[str, Any]:
    return {
        "box": list(line.box), "text": line.text, "score": line.score,
        "lang": line.lang, "line_id": line.line_id,
        "word_localization": line.word_localization,
        "coordinate_space": line.coordinate_space,
        "words": [{
            "box": list(word.box), "text": word.text, "score": word.score,
            "parent_line_id": word.parent_line_id, "lang": word.lang,
            "coordinate_space": word.coordinate_space,
        } for word in line.words],
    }


def _default_engine(languages: tuple[str, ...], device: str, model_cache: Path):
    # Set PaddleX's cache before importing Paddle/PaddleOCR. PaddleX expects the
    # parent of official_models as PADDLE_PDX_CACHE_HOME.
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(model_cache.parent)
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["MODELSCOPE_OFFLINE"] = "1"
    _validate_models(languages, model_cache)
    _block_network()
    _add_cudnn_to_path()
    import paddle
    if not paddle.device.is_compiled_with_cuda():
        raise RuntimeError("OCR worker requested CUDA, but installed Paddle has no CUDA support")
    paddle.device.set_device("gpu:0")

    # ocr.py retains a compatibility import for mixed CUDA DLL environments.
    # A None sentinel makes that optional import fail locally without loading
    # (or requiring) Torch in this worker.
    had_torch = "torch" in sys.modules
    previous_torch = sys.modules.get("torch")
    sys.modules["torch"] = None  # type: ignore[assignment]
    try:
        from .config import VisionConfig
        from .ocr import PaddleOcrEngine

        config = VisionConfig(device=device, ocr_langs=languages)
        engine = PaddleOcrEngine(config)
    finally:
        if had_torch:
            sys.modules["torch"] = previous_torch
        else:
            sys.modules.pop("torch", None)
    if "torch" in sys.modules and sys.modules["torch"] is not None:
        raise RuntimeError("Torch was loaded in the isolated OCR worker")
    return engine


def _validate_models(languages: tuple[str, ...], cache: Path) -> None:
    from .config import VisionConfig

    config = VisionConfig(device="cuda", ocr_langs=languages)
    names = {config.ocr_det_model, *(config.ocr_rec_models[lang] for lang in languages)}
    failures = []
    for name in sorted(names):
        directory = cache / name
        if not directory.is_dir():
            failures.append(f"missing model directory: {directory}")
            continue
        for filename in REQUIRED_MODEL_FILES:
            path = directory / filename
            try:
                if not path.is_file() or path.stat().st_size <= 0:
                    failures.append(f"missing or empty model file: {path}")
            except OSError as exc:
                failures.append(f"cannot inspect model file {path}: {exc}")
    if failures:
        raise OfflineModelError("offline OCR model preflight failed: " + "; ".join(failures))


def _add_cudnn_to_path() -> list[str]:
    """Put the pip cuDNN DLL folder on PATH before Paddle loads (Windows only).

    Paddle loads cudnn64_9.dll by name, and this worker never imports torch, so
    torch\\lib's copy is not available. Without this, a missing or renamed
    nvidia\\cudnn\\bin fails the first read with error 126. ``bin_backup`` is also
    accepted because that folder has been renamed before to avoid an in-process
    torch/paddle cuDNN clash. Returns the folders added.
    """
    if sys.platform != "win32":
        return []
    import importlib.util
    try:
        spec = importlib.util.find_spec("nvidia.cudnn")
    except (ImportError, ValueError):
        spec = None
    roots = list(spec.submodule_search_locations or []) if spec else []
    added = []
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    for root in roots:
        for name in ("bin", "bin_backup"):
            folder = Path(root) / name
            if (folder / "cudnn64_9.dll").is_file() and str(folder) not in path_parts:
                added.append(str(folder))
    if added:
        os.environ["PATH"] = os.pathsep.join(added + path_parts)
        logging.info("OCR worker added cuDNN folder(s) to PATH: %s", added)
    else:
        logging.warning("OCR worker found no pip cuDNN folder (nvidia/cudnn/bin); relying on PATH")
    return added


def _block_network() -> None:
    """Make PaddleX host fallback fail locally instead of downloading anything."""
    def denied(*_args, **_kwargs):
        raise OfflineModelError("network access is disabled in the OCR worker")

    socket.socket.connect = denied  # type: ignore[method-assign]
    socket.socket.connect_ex = denied  # type: ignore[method-assign]
    socket.create_connection = denied  # type: ignore[assignment]


class _TestFakeEngine:
    """Fixed fake output used only by the explicit ``--test-fake`` mode."""
    def read(self, image):
        from .types import OcrLine, OcrWord

        word = OcrWord((1.0, 1.0, 4.0, 4.0), "fake", 1.0, "en:0", "en")
        return [OcrLine((0.0, 0.0, float(image.width), float(image.height)), "fake", 1.0,
                        "en", "en:0", [word], "available")]


def serve(input_stream: TextIO, output_stream: TextIO, engine: Any,
          ready_metadata: dict[str, Any] | None = None) -> None:
    """Serve requests using an already initialized OCR engine (also testable with fakes)."""
    _json_line(output_stream, {"type": "ready", "ok": True, "pid": os.getpid(),
                               "torch_loaded": ("torch" in sys.modules
                                                and sys.modules["torch"] is not None),
                               **(ready_metadata or {})})
    while True:
        request: dict[str, Any] | None = None
        try:
            request = _read_line(input_stream)
            if request is None:
                return
            request_id = request.get("request_id")
            if not isinstance(request_id, str) or not request_id:
                raise WorkerProtocolError("request_id must be a non-empty string")
            operation = request.get("operation")
            if operation == "shutdown":
                _json_line(output_stream, {"type": "response", "request_id": request_id,
                                           "ok": True, "shutdown": True})
                return
            if operation != "read":
                raise WorkerProtocolError(f"unsupported operation: {operation!r}")
            image = _image_from_request(request)
            lines = engine.read(image)
            _json_line(output_stream, {"type": "response", "request_id": request_id, "ok": True,
                                       "lines": [_line_to_json(line) for line in lines]})
        except Exception as exc:  # structured protocol error; worker remains available when safe
            logging.exception("OCR request failed")
            request_id = request.get("request_id") if request else None
            if not isinstance(request_id, str) or not request_id:
                # A malformed frame without an ID cannot be correlated safely.
                return
            try:
                _json_line(output_stream, {"type": "response", "request_id": request_id,
                                           "ok": False, "error": {
                                               "code": type(exc).__name__, "message": str(exc)}})
            except Exception:
                return
            if isinstance(exc, WorkerProtocolError):
                return


def _model_cache_from_env() -> Path:
    configured = os.getenv("NELLY_OCR_MODEL_CACHE")
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path.home() / ".paddlex" / "official_models").resolve()


def main(argv: list[str] | None = None) -> int:
    # Configure before saving protocol_stdout: on Windows redirected streams can
    # default to cp1252, which cannot encode OCR output from non-Latin scripts.
    _configure_stdio_utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-fake", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    protocol_stdout = sys.stdout
    sys.stdout = sys.stderr
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    request: dict[str, Any] = {}
    try:
        languages = tuple(filter(None, os.getenv("NELLY_OCR_LANGS", "en").split(",")))
        unknown = sorted(set(languages) - {"en", "ar"})
        if not languages or unknown:
            raise ValueError(f"languages must be a non-empty subset of en,ar; invalid={unknown}")
        device = os.getenv("NELLY_OCR_DEVICE", "cuda")
        if device != "cuda":
            raise ValueError("isolated OCR worker requires NELLY_OCR_DEVICE=cuda")
        if args.test_fake:
            engine, metadata = _TestFakeEngine(), {"device": "fake", "languages": languages}
        else:
            engine = _default_engine(languages, device, _model_cache_from_env())
            import paddle
            metadata = {"device": paddle.device.get_device(), "languages": languages}
            if metadata["device"] != "gpu:0":
                raise RuntimeError(f"OCR worker did not select GPU device: {metadata['device']}")
        serve(sys.stdin, protocol_stdout, engine, metadata)
        return 0
    except BaseException as exc:
        logging.error("OCR worker startup/serve failure: %s\n%s", exc, traceback.format_exc())
        try:
            _json_line(protocol_stdout, {"type": "ready", "ok": False,
                                        "error": {"code": type(exc).__name__, "message": str(exc)}})
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
