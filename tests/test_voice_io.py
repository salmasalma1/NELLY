"""Mocked coverage for the QwenCleo/VoiceTut boundaries."""
import base64
import json
import os
import sys
import tempfile
import types
import wave
from pathlib import Path

sys.path.insert(0, ".")
from gateway.voice_io import (ASRError, QwenCleoASR, TTSError, VoiceConfig,
                              VoiceProfileRegistry, VoiceTutTTS, validate_transcript_event)
from gateway.session import Session


EVENT = {
    "event_type": "user.transcript", "schema_version": "1.0",
    "source": {"provider": "audio.cpp", "model": "QwenCleo-ASR-GGUF", "mode": "offline"},
    "original_text": "raw  Arabic-English phrase", "normalized_text": "raw normalized phrase",
    "language": "Arabic", "is_final": True,
    "normalization": {"status": "changed", "changes": [], "review_candidates": ["Web API"]},
    "context": {"active_project": "NELLY"}, "status": "ok", "error": None,
}


def config(root, **changes):
    values = dict(package_root=Path(root), asr_enabled=True, asr_base_url=None,
                  asr_model_id="qwencleo-asr", tts_enabled=True,
                  streaming_enabled=True, tts_base_url="http://127.0.0.1:8765",
                  tts_model="voicetut-yasmin", default_voice="yasmin",
                  asr_language="Arabic", asr_timeout=4, tts_timeout=4,
                  sample_rate_hz=48000, channels=1, sample_width_bytes=2)
    values.update(changes)
    return VoiceConfig(**values)


def test_validation():
    assert validate_transcript_event(EVENT) is EVENT
    for bad in ({**EVENT, "schema_version": "2.0"}, {**EVENT, "event_type": "x"},
                {**EVENT, "status": "error"}, {**EVENT, "normalized_text": "  "}):
        try:
            validate_transcript_event(bad)
            raise AssertionError("invalid transcript accepted")
        except Exception as exc:
            assert exc.__class__.__name__ == "TranscriptError"


def test_asr_isolation_and_utf8_event():
    with tempfile.TemporaryDirectory() as root:
        package = Path(root)
        (package / "tools").mkdir()
        (package / "tools" / "run_qwencleo_asr.ps1").write_text("", encoding="utf-8")
        audio = package / "input.wav"
        with wave.open(str(audio), "wb") as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(48000); wav.writeframes(b"\0\0" * 480)
        calls = []

        def runner(command, **kwargs):
            calls.append(command)
            target = Path(command[command.index("-EventJsonPath") + 1])
            target.write_text(json.dumps(EVENT, ensure_ascii=False), encoding="utf-8")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        service = QwenCleoASR(config(package), runner=runner)
        first = service.transcribe(audio, active_project="NELLY")
        second = service.transcribe(audio, active_project="NELLY")
        p1 = calls[0][calls[0].index("-EventJsonPath") + 1]
        p2 = calls[1][calls[1].index("-EventJsonPath") + 1]
        assert p1 != p2 and not Path(p1).exists() and not Path(p2).exists()
        assert first["original_text"] == EVENT["original_text"] == second["original_text"]
        assert "-ActiveProject" in calls[0]

        def missing(command, **kwargs):
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        try:
            QwenCleoASR(config(package), runner=missing).transcribe(audio)
            raise AssertionError("missing event was accepted")
        except ASRError:
            pass


def test_persistent_asr_server_reuses_remote_runtime_and_normalizes_once():
    package = Path(__file__).resolve().parents[2] / "Nelly Voice agent"
    audio = Path(tempfile.gettempdir()) / f"nelly-persistent-{os.getpid()}.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(48000); wav.writeframes(b"\0\0" * 480)

    class JsonResponse:
        def __init__(self, payload): self.payload = payload
        def raise_for_status(self): pass
        def json(self): return self.payload

    class PersistentHTTP:
        def __init__(self): self.posts = []
        def get(self, url, **_kwargs):
            if url.endswith("/health"): return JsonResponse({"status": "ok"})
            return JsonResponse({"data": [{"id": "qwencleo-asr", "configured": True, "loaded": True}]})
        def post(self, url, **kwargs):
            self.posts.append((url, kwargs["data"], kwargs["files"]["file"][1].read(4)))
            return JsonResponse({"text": "open vscode and github"})

    http = PersistentHTTP()
    service = QwenCleoASR(config(package, asr_base_url="http://127.0.0.1:8766"), http=http)
    try:
        first = service.transcribe(audio, language="English", active_project="NELLY")
        second = service.transcribe(audio, language="English", active_application="VS Code")
    finally:
        audio.unlink(missing_ok=True)
    assert len(http.posts) == 2  # Both requests used one configured remote model endpoint.
    assert http.posts[0][1] == {"model": "qwencleo-asr", "language": "English"}
    assert http.posts[0][2] == b"RIFF"
    assert first["original_text"] == "open vscode and github"
    assert first["normalized_text"] == "open VS Code and GitHub"
    assert first["context"] == {"active_project": "NELLY"}
    assert second["context"] == {"active_application": "VS Code"}
    assert service.timings["backend"] == "persistent"
    assert service.timings["runtime_startup_ms"] is None


def test_persistent_server_connection_failure_falls_back_to_cli_and_preserves_raw_on_normalizer_error():
    class OfflineHTTP:
        def get(self, *_args, **_kwargs):
            import requests
            raise requests.ConnectionError("connection refused")

    with tempfile.TemporaryDirectory() as root:
        package = Path(root)
        (package / "tools").mkdir()
        (package / "tools" / "run_qwencleo_asr.ps1").write_text("", encoding="utf-8")
        audio = package / "input.wav"
        with wave.open(str(audio), "wb") as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(48000); wav.writeframes(b"\0\0" * 480)

        def failed_after_asr(command, **_kwargs):
            raw_path = Path(command[command.index("-TextOutPath") + 1])
            raw_path.write_text("raw transcript exactly\n", encoding="utf-8")
            return types.SimpleNamespace(returncode=1, stdout="", stderr="normalizer failed")

        service = QwenCleoASR(config(package, asr_base_url="http://127.0.0.1:8766"),
                              runner=failed_after_asr, http=OfflineHTTP())
        event = service.transcribe(audio, language="English")
        assert service.timings["backend"] == "cli"
        assert event["original_text"] == "raw transcript exactly\n"
        assert event["normalized_text"] == event["original_text"]
        assert event["normalization"]["status"] == "failed"
        assert event["error"]["type"] == "NormalizationError"


class FakeResponse:
    def __init__(self, lines=(), content=b""):
        self.lines, self.content = lines, content
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def raise_for_status(self): pass
    def iter_lines(self, decode_unicode=True): return iter(self.lines)


class FakeHTTP:
    def __init__(self, response): self.response, self.payloads = response, []
    def post(self, url, **kwargs): self.payloads.append(kwargs["json"]); return self.response


def test_profiles_and_stream():
    with tempfile.TemporaryDirectory() as root:
        models = Path(root) / "models" / "voices"
        yasmin = models / "presets" / "yasmin" / "Yasmin.wav"
        personal = models / "profiles" / "my_voice"
        yasmin.parent.mkdir(parents=True); personal.mkdir(parents=True)
        yasmin.write_bytes(b"RIFFxxxxWAVE")
        (personal / "reference.wav").write_bytes(b"RIFFxxxxWAVE")
        (personal / "reference.txt").write_text("exact reference", encoding="utf-8")
        registry = VoiceProfileRegistry(Path(root))
        assert registry.resolve("yasmin").voice_id == "yasmin"
        assert registry.resolve("my_voice").reference_text == "exact reference"
        try:
            registry.resolve("C:/arbitrary.wav")
            raise AssertionError("arbitrary profile accepted")
        except TTSError:
            pass
        parts = [b"\x01\x00", b"\x02\x00"]
        lines = [
            "event: speech.audio.delta", "data: " + json.dumps({"type": "speech.audio.delta", "audio": base64.b64encode(parts[0]).decode()}), "",
            "event: speech.audio.delta", "data: " + json.dumps({"type": "speech.audio.delta", "audio": base64.b64encode(parts[1]).decode()}), "",
            "event: speech.audio.done", "data: {\"type\": \"speech.audio.done\"}", "",
        ]
        http = FakeHTTP(FakeResponse(lines))
        tts = VoiceTutTTS(config(root), http=http)
        events = list(tts.stream_pcm("final public response", session_id="s", turn_id="t"))
        chunks = [e for e in events if e["event"] == "assistant.audio.chunk"]
        assert [e["audio"] for e in chunks] == parts
        assert [e["sequence"] for e in chunks] == [1, 2]
        assert events[0]["event"] == "assistant.audio.started" and events[-1]["event"] == "assistant.audio.completed"
        assert http.payloads[0]["model"] == "voicetut-yasmin"
        assert "voice_ref" not in http.payloads[0]
        personal_payload = tts._payload("private profile selection", "my_voice", streaming=True)
        assert Path(personal_payload["voice_ref"]).is_relative_to(Path(root).resolve())
        assert personal_payload["reference_text"] == "exact reference"
        remote = VoiceTutTTS(config(root, tts_base_url="https://example.invalid"), http=http)
        try:
            remote._payload("speech", "my_voice", streaming=False)
            raise AssertionError("personal voice was allowed on a remote server")
        except TTSError:
            pass
        wav_buffer = __import__("io").BytesIO()
        with wave.open(wav_buffer, "wb") as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(48000); wav.writeframes(b"\x01\x00" * 240)
        wav_http = FakeHTTP(FakeResponse(content=wav_buffer.getvalue()))
        wav_tts = VoiceTutTTS(config(root), http=wav_http)
        assert wav_tts.synthesize_wav("public answer").startswith(b"RIFF")
        assert wav_http.payloads[0]["response_format"] == "wav"
        invalid = VoiceTutTTS(config(root), http=FakeHTTP(FakeResponse(content=b"RIFF1234WAVEaudio")))
        try:
            invalid.synthesize_wav("public answer")
            raise AssertionError("invalid WAV was accepted")
        except TTSError:
            pass


class FakeGraph:
    def __init__(self): self.init = None
    def stream(self, init, config):
        self.init = init
        self.final = {**init, "status": "dry_run", "nodes": []}
        yield {"director": {}}
    def get_state(self, config): return types.SimpleNamespace(values=self.final)


def test_session_shared_ingress_and_metadata():
    graph = FakeGraph()
    session = Session(graph=graph, approver=None)
    result = session.submit_transcript(EVENT)
    assert result["kind"] == "report"
    assert graph.init["goal"] == EVENT["normalized_text"]
    assert graph.init["task_source"] == "voice" and graph.init["language"] == "ar"
    assert graph.init["transcript_original"] == EVENT["original_text"]
    assert graph.init["transcript_normalization"]["review_candidates"] == ["Web API"]
    graph2 = FakeGraph()
    Session(graph=graph2, approver=None).submit("typed text")
    assert graph2.init["goal"] == "typed text" and graph2.init["task_source"] == "text"


def test_tts_failure_keeps_final_text():
    class BrokenTTS:
        config = types.SimpleNamespace(default_voice="yasmin", streaming_enabled=True)
        def stream_pcm(self, *args, **kwargs):
            yield {"event": "assistant.audio.started"}
            raise TTSError("VoiceTut is unavailable")
    graph = FakeGraph(); events = []
    session = Session(graph=graph, approver=None, on_audio_event=events.append, tts_service=BrokenTTS())
    result = session.submit_transcript(EVENT, voice_output=True)
    assert result["kind"] == "report" and result["text"]
    assert result["state"]["audio_delivery"] == "failed"
    assert events[-1]["event"] == "assistant.audio.failed"


test_validation()
test_asr_isolation_and_utf8_event()
test_profiles_and_stream()
test_session_shared_ingress_and_metadata()
test_tts_failure_keeps_final_text()
print("OK voice IO")
