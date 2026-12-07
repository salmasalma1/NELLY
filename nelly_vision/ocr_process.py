"""Host-side client for the isolated persistent PaddleOCR worker.

IPC is newline-delimited UTF-8 JSON over subprocess stdin/stdout. PIL images
are PNG-encoded (lossless) and base64-transported. The worker is serialized
behind a lock; the request deadline covers both pipe writing and response
waiting. A blocked write, timeout, malformed, stale, or mismatched response
poisons that process and requires explicit :meth:`restart` before another request.

Real cached-model smoke command (from the workspace root)::

    .venv_ocr\\Scripts\\python.exe -m nelly_vision.ocr_process --smoke samples\\01_en_ui_100_notepad_0016.png

The smoke path launches only the OCR environment, runs two inferences on the
same existing screenshot, and reports startup and second-call latency.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from .types import OcrLine, OcrWord

MAX_FRAME_BYTES = 128 * 1024 * 1024


class OcrProcessError(RuntimeError):
    """Base class for OCR worker lifecycle and protocol failures."""


class OcrWorkerStartupError(OcrProcessError):
    """The worker failed to initialize or did not become ready in time."""


class OcrWorkerUnavailable(OcrProcessError):
    """The worker is stopped, crashed, or requires an explicit restart."""


class OcrWorkerTimeout(OcrProcessError, TimeoutError):
    """A worker startup, request, or shutdown operation exceeded its timeout."""


class OcrWorkerRequestError(OcrProcessError):
    """The worker returned a structured error for one request."""


class OcrWorkerProtocolError(OcrProcessError):
    """A malformed, oversized, stale, or mismatched worker response."""


class SubprocessOcrEngine:
    """An ``OcrEngine`` implementation backed by a persistent isolated child.

    Restart policy is manual: a failed/timed-out child is never silently reused
    or relaunched. Call :meth:`restart` explicitly to start a fresh process.
    """

    def __init__(self, python_executable: str | os.PathLike[str] | None = None, *,
                 device: str = "cuda", languages: tuple[str, ...] = ("en",),
                 model_cache: str | os.PathLike[str] | None = None,
                 startup_timeout_s: float = 180.0, request_timeout_s: float = 60.0,
                 shutdown_timeout_s: float = 5.0, _test_fake_worker: bool = False):
        if device != "cuda":
            raise ValueError("the isolated OCR worker currently requires device='cuda'")
        if not languages or set(languages) - {"en", "ar"}:
            raise ValueError("languages must be a non-empty tuple containing only en and/or ar")
        for name, timeout in (("startup", startup_timeout_s), ("request", request_timeout_s),
                              ("shutdown", shutdown_timeout_s)):
            if timeout <= 0:
                raise ValueError(f"{name}_timeout_s must be positive")
        self.root = Path(__file__).resolve().parents[1]
        default_python = self.root / ".venv_ocr" / "Scripts" / "python.exe"
        if not default_python.exists():
            # No separate OCR venv: the worker never imports torch, so the agent's own
            # interpreter is safe even when torch and paddle ship different cuDNN builds.
            default_python = Path(sys.executable)
        self.python_executable = str(python_executable or os.getenv("NELLY_OCR_PYTHON") or default_python)
        self.device = device
        self.languages = tuple(languages)
        cache_value = model_cache or os.getenv("NELLY_OCR_MODEL_CACHE")
        self.model_cache = (Path(cache_value).expanduser().resolve() if cache_value
                            else (Path.home() / ".paddlex" / "official_models").resolve())
        self.startup_timeout_s = startup_timeout_s
        self.request_timeout_s = request_timeout_s
        self.shutdown_timeout_s = shutdown_timeout_s
        self._test_fake_worker = _test_fake_worker
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._responses: queue.Queue[bytes | BaseException | None] | None = None
        self._reader: threading.Thread | None = None
        self._writer: threading.Thread | None = None
        self._poisoned = False
        self.worker_info: dict[str, Any] | None = None
        self.start()

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None and not self._poisoned

    def _command(self) -> list[str]:
        command = [self.python_executable, "-m", "nelly_vision.ocr_worker"]
        if self._test_fake_worker:
            command.append("--test-fake")
        return command

    def _environment(self) -> dict[str, str]:
        env = os.environ.copy()
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = str(self.root) + (os.pathsep + existing if existing else "")
        # The worker protocol is newline-delimited UTF-8 JSON. Force redirected
        # standard streams to UTF-8 instead of inheriting Windows' cp1252 code page.
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["NELLY_OCR_DEVICE"] = self.device
        env["NELLY_OCR_LANGS"] = ",".join(self.languages)
        env["NELLY_OCR_MODEL_CACHE"] = str(self.model_cache)
        return env

    def start(self) -> None:
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                if not self._poisoned:
                    return
                raise OcrWorkerUnavailable("a poisoned worker must be stopped before restart")
            if self._process is not None:
                self._stop_process_locked()  # reap/close a child that exited before start() was called
            self._start_locked()

    def _start_locked(self) -> None:
        executable = Path(self.python_executable)
        if not executable.is_file():
            raise OcrWorkerStartupError(f"OCR Python executable not found: {executable}")
        try:
            process = subprocess.Popen(self._command(), cwd=self.root, env=self._environment(),
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=None, bufsize=0)
        except OSError as exc:
            raise OcrWorkerStartupError(f"could not start OCR worker: {exc}") from exc
        assert process.stdout is not None
        responses: queue.Queue[bytes | BaseException | None] = queue.Queue()

        def pump() -> None:
            try:
                while True:
                    line = process.stdout.readline(MAX_FRAME_BYTES + 1)
                    if not line:
                        responses.put(None)
                        return
                    responses.put(line)
            except BaseException as exc:  # transfer pipe errors to waiting caller
                responses.put(exc)

        self._process, self._responses = process, responses
        self._reader = threading.Thread(target=pump, name="nelly-ocr-ipc-reader", daemon=True)
        self._reader.start()
        self._poisoned = False
        try:
            ready = self._receive_locked(self.startup_timeout_s, "startup")
            if ready.get("type") != "ready" or ready.get("ok") is not True:
                error = ready.get("error") or {}
                raise OcrWorkerStartupError(
                    f"OCR worker initialization failed ({error.get('code', 'unknown')}): "
                    f"{error.get('message', 'no details')}" )
            self.worker_info = ready
        except BaseException:
            self._poisoned = True
            self._stop_process_locked()
            raise

    def _receive_locked(self, timeout: float, phase: str) -> dict[str, Any]:
        if self._responses is None:
            raise OcrWorkerUnavailable("OCR worker has no response channel")
        try:
            raw = self._responses.get(timeout=timeout)
        except queue.Empty as exc:
            self._poisoned = True
            self._stop_process_locked()
            raise OcrWorkerTimeout(f"OCR worker {phase} timed out after {timeout:.3f}s") from exc
        if raw is None:
            self._poisoned = True
            code = self._process.poll() if self._process else None
            raise OcrWorkerUnavailable(f"OCR worker exited unexpectedly (exit code {code})")
        if isinstance(raw, BaseException):
            self._poisoned = True
            raise OcrWorkerUnavailable(f"OCR worker response pipe failed: {raw}") from raw
        if len(raw) > MAX_FRAME_BYTES or not raw.endswith(b"\n"):
            self._poisoned = True
            raise OcrWorkerProtocolError("worker response frame is oversized or unterminated")
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._poisoned = True
            raise OcrWorkerProtocolError("worker returned malformed UTF-8 JSON") from exc
        if not isinstance(message, dict):
            self._poisoned = True
            raise OcrWorkerProtocolError("worker response must be a JSON object")
        return message

    def _write_frame_locked(self, frame: bytes, deadline: float, phase: str) -> None:
        """Write one complete frame without letting a blocked pipe write block the host.

        ``Popen(..., bufsize=0)`` exposes a raw pipe whose ``write`` may be short
        and may block while the child is not reading. A dedicated daemon writer
        keeps that blocking operation off the caller thread. The caller waits
        only until the shared request/shutdown deadline; on timeout the child is
        terminated first (which breaks its pipe read end), then the writer is
        joined briefly. The pipe is never reused after a send timeout.
        """
        process = self._process
        if process is None or process.stdin is None:
            raise OcrWorkerUnavailable("OCR worker has no writable request pipe")

        completed: queue.Queue[BaseException | None] = queue.Queue(maxsize=1)

        def write_all() -> None:
            try:
                remaining = frame
                while remaining:
                    written = process.stdin.write(remaining)
                    if (written is None or isinstance(written, bool)
                            or not isinstance(written, int) or written <= 0):
                        raise OSError("OCR worker pipe accepted no request bytes")
                    remaining = remaining[written:]
                process.stdin.flush()
                completed.put_nowait(None)
            except BaseException as exc:  # transfer writer failures to the caller
                try:
                    completed.put_nowait(exc)
                except queue.Full:
                    pass

        writer = threading.Thread(target=write_all, name=f"nelly-ocr-ipc-{phase}-writer", daemon=True)
        self._writer = writer
        writer.start()
        remaining_s = deadline - time.monotonic()
        try:
            if remaining_s <= 0:
                raise queue.Empty
            result = completed.get(timeout=remaining_s)
        except queue.Empty as exc:
            self._poisoned = True
            self._stop_process_locked()
            timeout_s = self.shutdown_timeout_s if phase == "shutdown" else self.request_timeout_s
            raise OcrWorkerTimeout(
                f"OCR worker {phase} write timed out within the {timeout_s:.3f}s deadline"
            ) from exc
        finally:
            # On success the writer is already at its return path. On failure,
            # _stop_process_locked() terminates the child before this short join.
            writer.join(timeout=0.1)
            if not writer.is_alive() and self._writer is writer:
                self._writer = None

        if result is not None:
            self._poisoned = True
            self._stop_process_locked()
            raise OcrWorkerUnavailable(f"OCR worker {phase} request pipe failed") from result

    @staticmethod
    def _encode_image(image: Image.Image) -> str:
        if not isinstance(image, Image.Image):
            raise TypeError("read() expects a PIL.Image.Image")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    def read(self, image: Image.Image) -> list[OcrLine]:
        encoded = self._encode_image(image)
        request_id = uuid.uuid4().hex
        request = {"type": "request", "request_id": request_id, "operation": "read",
                   "image_png_b64": encoded}
        frame = (json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(frame) > MAX_FRAME_BYTES:
            raise OcrWorkerProtocolError("encoded image request exceeds configured frame maximum")
        with self._lock:
            self._assert_healthy_locked()
            deadline = time.monotonic() + self.request_timeout_s
            self._write_frame_locked(frame, deadline, "request")
            remaining_s = deadline - time.monotonic()
            if remaining_s <= 0:
                self._poisoned = True
                self._stop_process_locked()
                raise OcrWorkerTimeout(
                    f"OCR worker request timed out after {self.request_timeout_s:.3f}s total IPC deadline"
                )
            response = self._receive_locked(remaining_s, "request")
            if response.get("type") != "response" or response.get("request_id") != request_id:
                self._poisoned = True
                self._stop_process_locked()
                raise OcrWorkerProtocolError("worker response type or request ID did not match")
            if response.get("ok") is not True:
                error = response.get("error")
                if not isinstance(error, dict):
                    self._poisoned = True
                    self._stop_process_locked()
                    raise OcrWorkerProtocolError("worker error response is malformed")
                raise OcrWorkerRequestError(
                    f"OCR request failed ({error.get('code', 'unknown')}): {error.get('message', '')}")
            try:
                return self._decode_lines(response.get("lines"))
            except OcrWorkerProtocolError:
                self._poisoned = True
                self._stop_process_locked()
                raise

    def _decode_lines(self, raw_lines: Any) -> list[OcrLine]:
        if not isinstance(raw_lines, list):
            raise OcrWorkerProtocolError("successful response must contain a lines array")
        try:
            lines = []
            for item in raw_lines:
                if not isinstance(item, dict):
                    raise ValueError("line must be an object")
                words_raw = item["words"]
                if not isinstance(words_raw, list):
                    raise ValueError("words must be an array")
                words = [OcrWord(
                    box=self._box(word["box"]), text=self._text(word["text"]),
                    score=self._score(word.get("score")),
                    parent_line_id=self._text(word["parent_line_id"]),
                    lang=self._text(word["lang"]),
                    coordinate_space=self._coordinate_space(word.get("coordinate_space")),
                ) for word in words_raw]
                lines.append(OcrLine(
                    box=self._box(item["box"]), text=self._text(item["text"]),
                    score=self._score(item.get("score")), lang=self._text(item["lang"]),
                    line_id=self._optional_text(item.get("line_id")), words=words,
                    word_localization=self._word_localization(item["word_localization"]),
                    coordinate_space=self._coordinate_space(item.get("coordinate_space")),
                ))
            return lines
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OcrWorkerProtocolError(f"invalid OCR line data: {exc}") from exc

    @staticmethod
    def _text(value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("text fields must be strings")
        return value

    @classmethod
    def _optional_text(cls, value: Any) -> str | None:
        return None if value is None else cls._text(value)

    @staticmethod
    def _score(value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("score must be numeric or null")
        if not math.isfinite(float(value)):
            raise ValueError("score must be finite")
        return float(value)

    @staticmethod
    def _box(value: Any) -> tuple[float, float, float, float]:
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            raise ValueError("box must have four coordinates")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
            raise ValueError("box coordinates must be numeric")
        box = tuple(float(v) for v in value)
        if not all(math.isfinite(v) for v in box):
            raise ValueError("box coordinates must be finite")
        return box  # units remain image pixels

    @staticmethod
    def _word_localization(value: Any) -> str:
        if value not in ("available", "unavailable"):
            raise ValueError("invalid word_localization value")
        return value

    @staticmethod
    def _coordinate_space(value: Any) -> str:
        if value not in (None, "image_pixels"):
            raise ValueError("unsupported coordinate_space")
        return "image_pixels"

    def _assert_healthy_locked(self) -> None:
        if self._poisoned:
            raise OcrWorkerUnavailable("OCR worker is poisoned; call restart() explicitly")
        if self._process is None:
            raise OcrWorkerUnavailable("OCR worker is stopped; call start()")
        code = self._process.poll()
        if code is not None:
            self._poisoned = True
            raise OcrWorkerUnavailable(f"OCR worker exited unexpectedly (exit code {code})")

    def restart(self) -> None:
        """Explicitly stop any prior process and initialize a fresh worker."""
        with self._lock:
            self._stop_process_locked()
            self._poisoned = False
            self.worker_info = None
            self._start_locked()

    def close(self) -> None:
        with self._lock:
            process = self._process
            if process is None:
                return
            if process.poll() is None and not self._poisoned and process.stdin is not None:
                request_id = uuid.uuid4().hex
                deadline = time.monotonic() + self.shutdown_timeout_s
                try:
                    frame = json.dumps({"type": "request", "request_id": request_id,
                                        "operation": "shutdown"}).encode("utf-8") + b"\n"
                    self._write_frame_locked(frame, deadline, "shutdown")
                    remaining_s = deadline - time.monotonic()
                    if remaining_s <= 0:
                        raise OcrWorkerTimeout("OCR worker shutdown deadline expired while sending")
                    response = self._receive_locked(remaining_s, "shutdown")
                    if (response.get("type") != "response" or response.get("request_id") != request_id
                            or response.get("ok") is not True or response.get("shutdown") is not True):
                        raise OcrWorkerProtocolError("worker did not acknowledge clean shutdown")
                    remaining_s = deadline - time.monotonic()
                    if remaining_s <= 0:
                        raise subprocess.TimeoutExpired("OCR worker shutdown", self.shutdown_timeout_s)
                    process.wait(timeout=remaining_s)
                except (OcrProcessError, OSError, subprocess.TimeoutExpired):
                    self._stop_process_locked()
                    self._process = None
                    return
                self._stop_process_locked()  # close both pipe handles after acknowledged clean exit
            else:
                self._stop_process_locked()
            self._process = None
            self._responses = None
            self._reader = None
            self.worker_info = None

    def _stop_process_locked(self) -> None:
        process = self._process
        if process is None:
            return

        # Terminate the child BEFORE closing the parent's stdin handle. Closing a
        # pipe while another thread is blocked in write/flush can itself block;
        # terminating the reader first causes the pending write to fail.
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=1.0)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                    process.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass

        writer = self._writer
        if writer is not None and writer is not threading.current_thread():
            writer.join(timeout=0.25)
            if not writer.is_alive():
                self._writer = None
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=0.25)

        # The child has exited, so these closes no longer wait for a consumer.
        for pipe in (process.stdin, process.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass

        self._responses = None
        self._reader = None
        self._process = None
        self.worker_info = None

    def __enter__(self) -> "SubprocessOcrEngine":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _smoke(image_path: Path) -> int:
    if not image_path.is_file():
        raise FileNotFoundError(f"smoke screenshot not found: {image_path}")
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    start = time.perf_counter()
    engine = SubprocessOcrEngine(languages=("en",))
    startup_s = time.perf_counter() - start
    try:
        engine.read(image)  # initialize/run warmup inference
        warm_start = time.perf_counter()
        lines = engine.read(image)
        warm_s = time.perf_counter() - warm_start
        print(json.dumps({"worker_pid": (engine.worker_info or {}).get("pid"),
                          "device": (engine.worker_info or {}).get("device", engine.device),
                          "languages": engine.languages,
                          "startup_s": startup_s, "warm_inference_s": warm_s,
                          "line_count": len(lines),
                          "lines": [{"text": line.text, "box": line.box, "score": line.score,
                                     "lang": line.lang, "line_id": line.line_id,
                                     "words": [{"text": word.text, "box": word.box,
                                                "score": word.score, "lang": word.lang}
                                               for word in line.words]} for line in lines],
                          "model_cache": str(engine.model_cache)},
                         ensure_ascii=False, indent=2))
    finally:
        engine.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", type=Path, metavar="SCREENSHOT",
                        help="run one cached-model GPU OCR smoke test")
    args = parser.parse_args(argv)
    if args.smoke:
        return _smoke(args.smoke.resolve())
    parser.error("use --smoke SCREENSHOT")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
