"""Same-origin FastAPI transport for the existing NELLY Session and voice adapters."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from gateway.session import Session
from graph import safety_port
from gateway.voice_io import (ASRError, QwenCleoASR, TTSError,
                              VoiceTutTTS, inspect_input_wav, validate_transcript_event)


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
MAX_TEXT_CHARS = 20000
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_LOGGER = logging.getLogger(__name__)


class TurnRequest(BaseModel):
    text: str | None = None
    transcript_event: dict[str, Any] | None = None
    confirmed_text: str | None = None
    voice_output: bool = False
    voice_id: str = "yasmin"


class SpeechRequest(BaseModel):
    text: str
    voice_id: str = "yasmin"


class SessionStore:
    """Small in-memory conversation registry; graph checkpoints remain owned by Session."""

    def __init__(self):
        self.sessions: dict[str, Session] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.touched: dict[str, float] = {}
        self.greetings: set[str] = set()
        try:
            self.max_sessions = max(1, int(os.getenv("NELLY_WEB_MAX_SESSIONS", "64")))
        except ValueError:
            self.max_sessions = 64
        self.guard = asyncio.Lock()

    async def get(self, session_id: str) -> tuple[Session, asyncio.Lock]:
        if not _SESSION_ID.fullmatch(session_id):
            raise HTTPException(400, "Invalid session id")
        async with self.guard:
            if session_id not in self.sessions:
                if len(self.sessions) >= self.max_sessions:
                    idle = [sid for sid, lock in self.locks.items() if not lock.locked() and sid not in {session_id}]
                    if not idle:
                        raise HTTPException(429, "Session capacity reached; retry shortly")
                    expired = min(idle, key=lambda sid: self.touched.get(sid, 0))
                    self.sessions.pop(expired, None); self.locks.pop(expired, None); self.touched.pop(expired, None)
                session = Session(approver=None)
                session.session_id = session_id
                self.sessions[session_id] = session
                self.locks[session_id] = asyncio.Lock()
            self.touched[session_id] = time.monotonic()
            return self.sessions[session_id], self.locks[session_id]

    async def claim_greeting(self, session_id: str) -> bool:
        async with self.guard:
            if session_id in self.greetings:
                return False
            self.greetings.add(session_id)
            return True


def _public_result(result: dict) -> dict:
    if result.get("kind") != "report":
        raise HTTPException(422, result.get("text", "Request was not accepted"))
    return {"kind": "report", "text": result["text"], "report": result["report"],
            "task_id": result["report"].get("task_id"),
            "audio_delivery": (result.get("state") or {}).get("audio_delivery")}


async def _parse_json_model(request: Request, model_type):
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise HTTPException(415, "Send a JSON request")
    try:
        announced = int(request.headers.get("content-length", "0"))
    except ValueError:
        announced = 0
    if announced > 1024 * 1024:
        raise HTTPException(413, "JSON request exceeds the 1 MiB limit")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 1024 * 1024:
            raise HTTPException(413, "JSON request exceeds the 1 MiB limit")
    try:
        return model_type.model_validate_json(bytes(data))
    except Exception as exc:
        raise HTTPException(422, "Invalid request payload") from exc


def create_app(*, store: SessionStore | None = None) -> FastAPI:
    app = FastAPI(title="NELLY Voice Gateway", version="1.0.0")
    app.state.sessions = store or SessionStore()
    app.state.asr_busy = False
    app.state.asr = QwenCleoASR()
    app.state.tts = VoiceTutTTS()
    app.state.greeting = {
        "enabled": os.getenv("NELLY_GREETING_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"},
        "text": os.getenv("NELLY_GREETING_TEXT", "أهلاً بيك! أنا نيللي، مساعدتك الذكية. قولّي محتاج تعمل إيه، وهننجزه سوا خطوة بخطوة."),
        "speak": os.getenv("NELLY_GREETING_SPEAK", "1").strip().lower() not in {"0", "false", "no", "off"},
        "voice_id": os.getenv("NELLY_GREETING_VOICE_ID", "yasmin").strip(),
    }
    if app.state.greeting["voice_id"] != "yasmin":
        app.state.greeting["voice_id"] = "yasmin"

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        # Pydantic errors may echo the submitted transcript in their `input` field.
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=422, content={"detail": "Invalid request payload"})

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "service": "nelly-voice-gateway"}

    @app.get("/api/voice/readiness")
    async def readiness():
        cfg = app.state.asr.config
        runner_ready = (cfg.package_root / "tools" / "run_qwencleo_asr.ps1").is_file()
        model_ready = (cfg.package_root / "models" / "QwenCleo-ASR-GGUF" / "qwencleo-asr-q8_0.gguf").is_file()
        asr_probe = getattr(app.state.asr, "persistent_readiness", None)
        asr_server = (await run_in_threadpool(asr_probe) if callable(asr_probe)
                      else {"configured": False, "ready": False,
                            "model_available": False, "model_loaded": False})
        try:
            import llm
            planning_ready = llm.available()
        except Exception:
            planning_ready = False
        tts_state = {"enabled": app.state.tts.config.tts_enabled, "ready": False,
                     "server_ready": False, "model_available": False,
                     "base_url": app.state.tts.config.tts_base_url, "model": app.state.tts.config.tts_model}
        profile_status = {}
        for profile_id in ("yasmin", "my_voice"):
            try:
                app.state.tts.profiles.resolve(profile_id)
                profile_status[profile_id] = True
            except TTSError:
                profile_status[profile_id] = False
        try:
            ready_payload = await run_in_threadpool(app.state.tts.readiness)
            tts_state.update({"server_ready": True, "model_available": True,
                              "ready": bool(app.state.tts.config.tts_enabled),
                              "runtime": ready_payload["health"].get("runtime")})
        except TTSError as exc:
            tts_state["error"] = str(exc)
        try:
            safety = safety_port.safety_status()
        except RuntimeError as exc:
            safety = {"provider": "mock", "mock": True, "live_safe": False,
                      "live_input_requested": safety_port.live_input_requested(), "reason": str(exc)}
        return {"asr": {"enabled": cfg.asr_enabled, "runner_ready": runner_ready,
                         "model_ready": model_ready, "input_format": "WAV PCM, mono, 48 kHz, 16-bit",
                         "max_duration_seconds": cfg.max_audio_duration_seconds,
                         "backend": "persistent" if getattr(cfg, "asr_base_url", None) else "cli",
                         "server": asr_server},
                "planning": {"ready": bool(planning_ready), "configured": bool(planning_ready),
                             "status": "configured" if planning_ready else "unavailable"},
                "safety": safety, "greeting": {"enabled": app.state.greeting["enabled"]},
                "tts": {**tts_state, "profiles": profile_status}}

    @app.post("/api/voice/transcribe")
    async def transcribe(request: Request, language: str | None = None,
                         active_project: str | None = None, active_application: str | None = None):
        request_started = time.perf_counter()
        if not app.state.asr.config.asr_enabled:
            raise HTTPException(503, "Voice input is disabled")
        if request.headers.get("content-type", "").split(";", 1)[0].lower() not in {
                "audio/wav", "audio/x-wav", "application/octet-stream"}:
            raise HTTPException(415, "Upload a WAV audio file")
        try:
            announced_size = int(request.headers.get("content-length", "0"))
        except ValueError:
            announced_size = 0
        if announced_size > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Audio file exceeds the 100 MiB limit")
        if active_project is not None and len(active_project) > 120:
            raise HTTPException(422, "Project context is too long")
        if active_application is not None and len(active_application) > 200:
            raise HTTPException(422, "Application context is too long")
        if app.state.asr_busy:
            raise HTTPException(429, "Transcription is busy; retry shortly")
        app.state.asr_busy = True
        try:
            with tempfile.TemporaryDirectory(prefix="nelly-upload-") as directory:
                wav_path = Path(directory) / "input.wav"
                upload_started = time.perf_counter()
                size = 0
                with wav_path.open("wb") as target:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > MAX_UPLOAD_BYTES:
                            raise HTTPException(413, "Audio file exceeds the 100 MiB limit")
                        target.write(chunk)
                if size == 0:
                    raise HTTPException(400, "Audio file is empty")
                upload_ms = round((time.perf_counter() - upload_started) * 1000, 3)
                try:
                    audio_validation_started = time.perf_counter()
                    wav_info = inspect_input_wav(
                        wav_path, max_duration_seconds=app.state.asr.config.max_audio_duration_seconds)
                    audio_validation_ms = round((time.perf_counter() - audio_validation_started) * 1000, 3)
                    event = await run_in_threadpool(
                        app.state.asr.transcribe, wav_path, language=language,
                        active_project=active_project, active_application=active_application,
                        validated_wav_info=wav_info)
                except ASRError as exc:
                    raise HTTPException(422, str(exc)) from exc
                timings = dict(getattr(app.state.asr, "timings", {}) or {})
                timings.update({
                    "request_received_ms": 0.0,
                    "audio_validation_ms": audio_validation_ms,
                    "upload_ms": upload_ms,
                    "total_transcription_ms": round((time.perf_counter() - request_started) * 1000, 3),
                })
                _LOGGER.info("voice_transcription_timing %s", json.dumps(timings, separators=(",", ":")))
                return {"event": event, "timings": timings}
        finally:
            app.state.asr_busy = False

    @app.post("/api/sessions/{session_id}/turns")
    async def submit_turn(session_id: str, http_request: Request):
        request = await _parse_json_model(http_request, TurnRequest)
        session, lock = await app.state.sessions.get(session_id)
        if request.voice_output:
            raise HTTPException(422, "Request speech output through the voice WebSocket")
        if request.voice_id not in {"yasmin", "my_voice"}:
            raise HTTPException(422, "Unknown voice profile")
        async with lock:
            if request.transcript_event is not None:
                try:
                    validate_transcript_event(request.transcript_event)
                except ASRError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if not request.confirmed_text or len(request.confirmed_text) > MAX_TEXT_CHARS:
                    raise HTTPException(422, "Confirm the transcript before submitting")
                result = await run_in_threadpool(
                    session.submit_transcript, request.transcript_event,
                    confirmed_text=request.confirmed_text)
            elif isinstance(request.text, str) and request.text.strip() and len(request.text) <= MAX_TEXT_CHARS:
                result = await run_in_threadpool(session.submit, request.text)
            else:
                raise HTTPException(422, "Provide non-empty text or a confirmed transcript")
        return _public_result(result)

    @app.post("/api/voice/synthesize")
    async def synthesize(http_request: Request):
        request = await _parse_json_model(http_request, SpeechRequest)
        if not request.text.strip() or len(request.text) > MAX_TEXT_CHARS:
            raise HTTPException(422, "Speech text is empty or too long")
        if request.voice_id not in {"yasmin", "my_voice"}:
            raise HTTPException(422, "Unknown voice profile")
        try:
            audio = await run_in_threadpool(app.state.tts.synthesize_wav, request.text, request.voice_id)
        except TTSError as exc:
            raise HTTPException(503, str(exc)) from exc
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.websocket("/api/voice/ws")
    async def voice_socket(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        if origin:
            allowed = {item.strip().rstrip("/") for item in os.getenv(
                "NELLY_WEB_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000").split(",") if item.strip()}
            origin_scheme = "https" if websocket.url.scheme == "wss" else "http"
            same_origin = origin.rstrip("/") == f"{origin_scheme}://{websocket.url.netloc}"
            if origin.rstrip("/") not in allowed and not same_origin:
                await websocket.close(code=1008)
                return
        session_id = websocket.query_params.get("session_id") or uuid.uuid4().hex
        session, session_lock = await app.state.sessions.get(session_id)
        session.tts_service = app.state.tts
        await websocket.accept()
        loop = asyncio.get_running_loop()
        outbound: asyncio.Queue[dict] = asyncio.Queue(maxsize=32)
        disconnected = asyncio.Event()
        active: set[asyncio.Task] = set()

        async def enqueue(event: dict):
            await outbound.put(event)

        def from_worker(event: dict):
            if disconnected.is_set():
                return
            payload = dict(event)
            payload["request_id"] = current_request.get("id")
            audio_bytes = payload.pop("audio", None)
            if audio_bytes is not None:
                payload["audio_base64"] = base64.b64encode(audio_bytes).decode("ascii")
            future = asyncio.run_coroutine_threadsafe(enqueue(payload), loop)
            try:
                future.result(timeout=15)
            except Exception:
                future.cancel()
                session.cancel_audio()

        def response_from_worker(response: dict):
            if disconnected.is_set():
                return
            event = {"event": "assistant.turn.response", "session_id": session_id,
                     "request_id": current_request.get("id"), "text": response["text"],
                     "report": response["report"]}
            future = asyncio.run_coroutine_threadsafe(enqueue(event), loop)
            try:
                future.result(timeout=15)
            except Exception:
                future.cancel()

        current_request = {"id": None}
        session.on_audio_event = from_worker
        session.on_response = response_from_worker
        seen_requests: set[str] = set()

        async def sender():
            while not disconnected.is_set():
                event = await outbound.get()
                await websocket.send_json(event)

        sender_task = asyncio.create_task(sender())
        async def execute(message: dict, request_id: str):
            try:
                async with session_lock:
                    current_request["id"] = request_id
                    await enqueue({"event": "assistant.turn.started", "session_id": session_id,
                                   "request_id": request_id})
                    if message.get("type") == "turn.retry":
                        result = await run_in_threadpool(session.retry_failed_task, message.get("task_id", ""))
                    elif message.get("type") == "turn.text":
                        result = await run_in_threadpool(session.submit, message.get("text", ""),
                                                         voice_output=bool(message.get("voice_output")),
                                                         voice_id=message.get("voice_id", "yasmin"))
                    else:
                        result = await run_in_threadpool(
                            session.submit_transcript, message.get("transcript_event"),
                            confirmed_text=message.get("confirmed_text"),
                            voice_output=bool(message.get("voice_output")),
                            voice_id=message.get("voice_id", "yasmin"))
                    if result.get("kind") == "report":
                        final_state = result.get("state") or {}
                        outcome = result["report"].get("outcome")
                        terminal = "assistant.turn.failed" if outcome in {"provider_rate_limited", "provider_unavailable",
                            "provider_auth_error", "planner_failed", "worker_failed"} else "assistant.turn.completed"
                        await enqueue({"event": terminal, "session_id": session_id,
                                       "request_id": request_id, "text": result["text"],
                                       "message": result["text"], "status": outcome,
                                       "task_id": result["report"].get("task_id"),
                                       "retryable": bool(session.recovery and session.recovery.get("safe_to_retry")),
                                       "retry_after_seconds": final_state.get("retry_after_seconds"),
                                       "report": result["report"],
                                       "audio_delivery": final_state.get("audio_delivery")})
                    else:
                        await enqueue({"event": "assistant.turn.failed", "session_id": session_id,
                                       "request_id": request_id, "message": result.get("text", "Request failed")})
            except Exception:
                await enqueue({"event": "assistant.turn.failed", "session_id": session_id,
                               "request_id": request_id, "message": "NELLY could not complete this turn"})
            finally:
                current_request["id"] = None

        try:
            while True:
                message = await websocket.receive_json()
                if not isinstance(message, dict):
                    await enqueue({"event": "gateway.error", "message": "Expected a JSON object"})
                    continue
                if len(json.dumps(message, ensure_ascii=False).encode("utf-8")) > 256 * 1024:
                    await enqueue({"event": "gateway.error", "message": "Message exceeds the 256 KiB limit"})
                    continue
                kind = message.get("type")
                if kind == "session.hello":
                    recovery = session.recovery
                    await enqueue({"event": "session.state", "session_id": session_id,
                                   "recovery": ({"task_id": recovery.get("task_id"),
                                                 "retryable": recovery.get("safe_to_retry"),
                                                 "status": recovery.get("status"),
                                                 "retry_after_at": recovery.get("retry_after_at"),
                                                 "retry_after_seconds": max(0, int(recovery.get("retry_after_at", 0) - time.time()))}
                                                if recovery else None)})
                    if app.state.greeting["enabled"] and not message.get("greeting_seen"):
                        claimed = await app.state.sessions.claim_greeting(session_id)
                        if claimed:
                            await enqueue({"event": "assistant.greeting", "session_id": session_id,
                                           "text": app.state.greeting["text"],
                                           "speak": app.state.greeting["speak"],
                                           "voice_id": app.state.greeting["voice_id"]})
                    continue
                if kind == "audio.cancel":
                    if message.get("request_id") == current_request.get("id"):
                        session.cancel_audio()
                    continue
                if kind not in {"turn.text", "turn.transcript", "turn.retry"}:
                    await enqueue({"event": "gateway.error", "message": "Unsupported message type"})
                    continue
                request_id = message.get("request_id")
                if not isinstance(request_id, str) or not 1 <= len(request_id) <= 80:
                    await enqueue({"event": "gateway.error", "message": "A request_id is required"})
                    continue
                if request_id in seen_requests:
                    await enqueue({"event": "gateway.error", "request_id": request_id,
                                   "message": "Duplicate request_id"})
                    continue
                if len(active) >= 2:
                    await enqueue({"event": "gateway.error", "request_id": request_id,
                                   "message": "A turn is already in progress"})
                    continue
                seen_requests.add(request_id)
                if len(seen_requests) > 256:
                    seen_requests = {request_id}
                if kind == "turn.retry":
                    if not isinstance(message.get("task_id"), str) or not message["task_id"]:
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "A failed task id is required for retry"})
                        continue
                elif kind == "turn.text":
                    text = message.get("text")
                    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "Text is empty or exceeds the limit"})
                        continue
                    if not isinstance(message.get("voice_output", False), bool):
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "voice_output must be a boolean"})
                        continue
                    if message.get("voice_id", "yasmin") not in {"yasmin", "my_voice"}:
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "Unknown voice profile"})
                        continue
                else:
                    try:
                        validate_transcript_event(message.get("transcript_event"))
                    except ASRError as exc:
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": str(exc)})
                        continue
                    confirmed = message.get("confirmed_text")
                    if not isinstance(confirmed, str) or not confirmed.strip() or len(confirmed) > MAX_TEXT_CHARS:
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "Confirm a non-empty transcript before submitting"})
                        continue
                    if not isinstance(message.get("voice_output", False), bool):
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "voice_output must be a boolean"})
                        continue
                    if message.get("voice_id", "yasmin") not in {"yasmin", "my_voice"}:
                        await enqueue({"event": "assistant.turn.failed", "request_id": request_id,
                                       "message": "Unknown voice profile"})
                        continue
                if active:
                    session.cancel_audio()
                task = asyncio.create_task(execute(message, request_id))
                active.add(task)
                task.add_done_callback(active.discard)
        except WebSocketDisconnect:
            pass
        finally:
            disconnected.set()
            session.cancel_audio()
            for task in active:
                task.cancel()
            sender_task.cancel()
            await asyncio.gather(*active, sender_task, return_exceptions=True)

    if FRONTEND.is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        async def frontend():
            page = (FRONTEND / "index.html").read_text(encoding="utf-8")
            config = json.dumps(app.state.greeting, ensure_ascii=False).replace("<", "\\u003c")
            page = page.replace("  <script src=\"/assets/app.js\" defer></script>",
                                f"  <script>window.NELLY_GREETING={config};</script>\n"
                                "  <script src=\"/assets/app.js\" defer></script>")
            return HTMLResponse(page)

    return app


app = create_app()
