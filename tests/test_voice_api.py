"""FastAPI transport checks. Run with the main project's .venv_perf dependencies."""
import asyncio
import io
import json
import os
import sys
import tempfile
import types
import wave
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, ".")
VOICE_PACKAGE_SRC = Path(__file__).resolve().parents[2] / "Nelly Voice agent" / "src"
sys.path.insert(0, str(VOICE_PACKAGE_SRC))
try:
    from fastapi.testclient import TestClient
except ImportError:
    print("SKIP test_voice_api.py: install FastAPI extras from requirements.txt")
    raise SystemExit(0)

from gateway.session import Session
from gateway.voice_io import QwenCleoASR, VoiceConfig, VoiceProfileRegistry
from gateway.web_api import SessionStore, create_app
from nelly_domain_normalizer import NELLYDomainNormalizer
from qwencleo_adapter import QwenCleoAdapter
from voice_pipeline import process_qwencleo_transcript

EVENT = {
    "event_type": "user.transcript", "schema_version": "1.0",
    "source": {"provider": "audio.cpp", "model": "QwenCleo-ASR-GGUF", "mode": "offline"},
    "original_text": "raw phrase", "normalized_text": "normalized phrase", "language": "English",
    "is_final": True, "normalization": {"status": "unchanged", "changes": [], "review_candidates": []},
    "context": {}, "status": "ok", "error": None,
}


def wav_bytes():
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(48000); wav.writeframes(b"\0\0" * 240)
    return out.getvalue()


class FakeGraph:
    def stream(self, init, config):
        self.init = init
        self.final = {**init, "status": "dry_run", "nodes": []}
        yield {"director": {}}
    def get_state(self, config): return types.SimpleNamespace(values=self.final)


class FakeASR:
    def __init__(self, config): self.config = config; self.calls = []
    def transcribe(self, path, **kwargs):
        assert Path(path).is_file()
        self.calls.append(kwargs)
        return EVENT


class FakeTTS:
    def __init__(self):
        self.config = types.SimpleNamespace(tts_enabled=False, streaming_enabled=True,
                                            default_voice="yasmin", tts_base_url="http://127.0.0.1:8765",
                                            tts_model="voicetut-yasmin")
        self.profiles = VoiceProfileRegistry(Path("."))
    def readiness(self):
        from gateway.voice_io import TTSError
        raise TTSError("VoiceTut is unavailable or not ready")
    def synthesize_wav(self, *_args, **_kwargs):
        from gateway.voice_io import TTSError
        raise TTSError("VoiceTut is unavailable")
    def stream_pcm(self, text, voice_id, *, session_id, turn_id, cancelled=None):
        yield {"event": "assistant.audio.started", "session_id": session_id,
               "turn_id": turn_id, "format": "pcm_s16le", "sample_rate_hz": 48000,
               "channels": 1, "sample_width_bytes": 2}
        if cancelled and cancelled(): return
        yield {"event": "assistant.audio.chunk", "session_id": session_id,
               "turn_id": turn_id, "sequence": 1, "audio": b"\x00\x00"}
        yield {"event": "assistant.audio.completed", "session_id": session_id,
               "turn_id": turn_id, "chunks": 1}


class CountingNormalizer:
    def __init__(self):
        self.delegate = NELLYDomainNormalizer()
        self.calls = 0

    def normalize(self, text, context=None):
        self.calls += 1
        return self.delegate.normalize(text, context=context)


def test_asr_review_submit_and_transport():
    graph = FakeGraph()
    session = Session(graph=graph, approver=None)
    store = SessionStore()
    store.sessions["voice-test"] = session
    store.locks["voice-test"] = asyncio.Lock()
    socket_session = Session(graph=FakeGraph(), approver=None)
    store.sessions["socket-test"] = socket_session
    store.locks["socket-test"] = asyncio.Lock()
    app = create_app(store=store)
    app.state.asr = FakeASR(types.SimpleNamespace(
        package_root=Path("."), asr_enabled=True, max_audio_duration_seconds=60))
    app.state.tts = FakeTTS()
    # Avoid starting unrelated vision warmup threads in the API transport test.
    from vision import vision_adapter
    original_warmup = vision_adapter.warmup_async
    vision_adapter.warmup_async = lambda: None
    try:
        with TestClient(app) as client:
            assert client.get("/api/health").json()["status"] == "ok"
            audio = client.post("/api/voice/transcribe?language=English", content=wav_bytes(),
                                headers={"Content-Type": "audio/wav"})
            assert audio.status_code == 200, audio.text
            event = audio.json()["event"]
            assert event["normalized_text"] == EVENT["normalized_text"]
            assert app.state.asr.calls[0]["language"] == "English"
            bad = client.post("/api/voice/transcribe", content=b"not wav",
                              headers={"Content-Type": "audio/wav"})
            assert bad.status_code == 422
            submitted = client.post("/api/sessions/voice-test/turns", json={
                "transcript_event": event, "confirmed_text": "WebSocket instead"})
            assert submitted.status_code == 200, submitted.text
            assert graph.init["goal"] == "WebSocket instead"
            assert graph.init["transcript_original"] == "raw phrase"
            assert graph.init["transcript_normalized"] == "normalized phrase"
            assert graph.init["transcript_user_edited"] is True

            with client.websocket_connect("/api/voice/ws?session_id=socket-test") as socket:
                socket.send_json({"type": "turn.text", "request_id": "req-1", "text": "hello",
                                  "voice_output": True, "voice_id": "yasmin"})
                received = [socket.receive_json() for _ in range(6)]
                names = [event["event"] for event in received]
                assert "assistant.turn.response" in names
                assert "assistant.audio.started" in names and "assistant.audio.completed" in names
                chunk = next(event for event in received if event["event"] == "assistant.audio.chunk")
                assert chunk["request_id"] == "req-1" and chunk["audio_base64"] == "AAA="
                assert names[-1] == "assistant.turn.completed"
    finally:
        vision_adapter.warmup_async = original_warmup


def test_domain_normalization_runs_once_for_api_and_cli_session_boundaries():
    package_root = Path(__file__).resolve().parents[2] / "Nelly Voice agent"
    runner_script = package_root / "tools" / "run_qwencleo_asr.ps1"
    assert runner_script.is_file()
    raw_text = "open vscode and github"
    normalizer = CountingNormalizer()

    def simulated_packaged_runner(command, **_kwargs):
        def argument(name):
            return command[command.index(name) + 1]

        raw_path = Path(argument("-TextOutPath"))
        raw_path.write_text(raw_text, encoding="utf-8")
        context = {}
        active_project = argument("-ActiveProject")
        if active_project:
            context["active_project"] = active_project
        active_application = command[command.index("-ActiveApplication") + 1] if "-ActiveApplication" in command else None
        if active_application:
            context["active_application"] = active_application
        result = process_qwencleo_transcript(
            raw_path,
            normalized_output=argument("-NormalizedTextPath"),
            event_output=argument("-EventJsonPath"),
            context=context or None,
            language=argument("-Language"),
            adapter=QwenCleoAdapter(normalizer=normalizer),
        )
        return types.SimpleNamespace(returncode=0, stdout="", stderr="", event=result)

    asr = QwenCleoASR(
        replace(VoiceConfig.from_env(), package_root=package_root),
        runner=simulated_packaged_runner,
    )
    store = SessionStore()
    web_graph = FakeGraph()
    store.sessions["domain-boundary"] = Session(graph=web_graph, approver=None)
    store.locks["domain-boundary"] = asyncio.Lock()
    app = create_app(store=store)
    app.state.asr = asr
    app.state.tts = FakeTTS()

    from vision import vision_adapter
    original_warmup = vision_adapter.warmup_async
    vision_adapter.warmup_async = lambda: None
    try:
        with tempfile.TemporaryDirectory() as directory, TestClient(app) as client:
            wav_path = Path(directory) / "input.wav"
            wav_path.write_bytes(wav_bytes())
            response = client.post(
                "/api/voice/transcribe?language=English&active_project=NELLY",
                content=wav_path.read_bytes(), headers={"Content-Type": "audio/wav"},
            )
            assert response.status_code == 200, response.text
            event = response.json()["event"]
            assert event["original_text"] == raw_text
            assert event["normalized_text"] == "open VS Code and GitHub"
            assert len(event["normalization"]["changes"]) == 2
            assert normalizer.calls == 1

            submitted = client.post("/api/sessions/domain-boundary/turns", json={
                "transcript_event": event, "confirmed_text": event["normalized_text"],
            })
            assert submitted.status_code == 200, submitted.text
            assert web_graph.init["goal"] == "open VS Code and GitHub"
            assert web_graph.init["transcript_original"] == raw_text
            assert normalizer.calls == 1  # Session input does not run domain normalization again.

            cli_graph = FakeGraph()
            cli_session = Session(graph=cli_graph, approver=None, asr_service=asr)
            cli_result = cli_session.submit_audio(wav_path, language="English", active_project="NELLY")
            assert cli_result["kind"] == "report"
            assert cli_graph.init["goal"] == "open VS Code and GitHub"
            assert cli_graph.init["transcript_original"] == raw_text
            assert normalizer.calls == 2  # One call for each separate utterance/entry point.
    finally:
        vision_adapter.warmup_async = original_warmup


def test_greeting_is_static_immediate_and_deduplicated_without_services():
    original_key = os.environ.pop("NELLY_LLM_API_KEY", None)
    try:
        store = SessionStore()
        app = create_app(store=store)
        app.state.asr = FakeASR(types.SimpleNamespace(package_root=Path("."), asr_enabled=False,
                                                      max_audio_duration_seconds=60))
        app.state.tts = FakeTTS()
        with TestClient(app) as client:
            page = client.get("/")
            assert page.status_code == 200
            assert "NELLY_GREETING" in page.text and "أهلاً بيك! أنا نيللي" in page.text
            readiness = client.get("/api/voice/readiness").json()
            assert readiness["planning"]["ready"] is False
            assert readiness["asr"]["enabled"] is False
            assert readiness["tts"]["ready"] is False
            unavailable = client.post("/api/voice/synthesize", json={"text": "hello", "voice_id": "yasmin"})
            assert unavailable.status_code == 503
            with client.websocket_connect("/api/voice/ws?session_id=greeting-check") as socket:
                socket.send_json({"type": "session.hello", "greeting_seen": False})
                socket.receive_json()  # session state snapshot
                greeting = socket.receive_json()
                assert greeting["event"] == "assistant.greeting"
                assert greeting["voice_id"] == "yasmin" and greeting["speak"] is True
                assert greeting["text"].startswith("أهلاً بيك!")
            with client.websocket_connect("/api/voice/ws?session_id=greeting-check") as socket:
                socket.send_json({"type": "session.hello", "greeting_seen": True})
                socket.receive_json()  # same session state on reconnect
            assert asyncio.run(store.claim_greeting("greeting-check")) is False
        fallback_session = Session(graph=FakeGraph(), approver=None, tts_service=FakeTTS())
        fallback = fallback_session.submit("hello", voice_output=True, voice_id="yasmin")
        assert fallback["kind"] == "report" and fallback["state"]["audio_delivery"] == "failed"
        assert fallback["text"]
    finally:
        if original_key is not None:
            os.environ["NELLY_LLM_API_KEY"] = original_key


test_asr_review_submit_and_transport()
test_domain_normalization_runs_once_for_api_and_cli_session_boundaries()
test_greeting_is_static_immediate_and_deduplicated_without_services()
print("OK voice API")
