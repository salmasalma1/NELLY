"""Boundaries to the packaged QwenCleo runner and persistent VoiceTut server."""
from __future__ import annotations

import base64
import binascii
import json
import os
import ipaddress
import io
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

import requests

_ASR_SLOT = threading.BoundedSemaphore(1)
MAX_PCM_CHUNK_BYTES = 1024 * 1024


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)


def _asr_timings(audio_validation_ms: float, runtime_request_ms: float,
                 adapter_ms: float | None, normalization_ms: float | None,
                 event_validation_ms: float,
                 total_started: float, backend: str) -> dict[str, Any]:
    # audio.cpp does not expose separate startup, weight-load, and inference spans
    # in the transcription response; leave those measurements explicitly unknown.
    return {
        "backend": backend,
        "request_received_ms": 0.0,
        "audio_validation_ms": audio_validation_ms,
        "runtime_startup_ms": None,
        "model_initialization_ms": None,
        "asr_inference_ms": None,
        "runtime_request_ms": runtime_request_ms,
        "adapter_ms": adapter_ms,
        "normalization_ms": normalization_ms,
        "event_validation_ms": event_validation_ms,
        "total_transcription_ms": _elapsed_ms(total_started),
    }


def _read_runner_timing(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _optional_timing(values: dict[str, Any], key: str) -> float | None:
    value = values.get(key)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class VoiceIOError(RuntimeError):
    """A safe, user-displayable voice input/output failure."""


class TranscriptError(VoiceIOError):
    pass


class ASRError(VoiceIOError):
    pass


class TTSError(VoiceIOError):
    pass


class AudioCancelled(TTSError):
    pass


@dataclass(frozen=True)
class VoiceConfig:
    package_root: Path
    asr_enabled: bool
    asr_base_url: str | None
    asr_model_id: str
    tts_enabled: bool
    streaming_enabled: bool
    tts_base_url: str
    tts_model: str
    default_voice: str
    asr_language: str
    asr_timeout: float
    tts_timeout: float
    sample_rate_hz: int
    channels: int
    sample_width_bytes: int
    max_audio_duration_seconds: int = 60
    tts_concurrency: int = 1

    @classmethod
    def from_env(cls) -> "VoiceConfig":
        default_root = Path(__file__).resolve().parents[2] / "Nelly Voice agent"
        return cls(
            package_root=Path(os.getenv("NELLY_VOICE_PACKAGE_ROOT", str(default_root))).expanduser().resolve(),
            asr_enabled=_env_bool("NELLY_ASR_ENABLED", True),
            asr_base_url=os.getenv("NELLY_ASR_BASE_URL", "").strip().rstrip("/") or None,
            asr_model_id=os.getenv("NELLY_ASR_MODEL_ID", "qwencleo-asr"),
            tts_enabled=_env_bool("NELLY_TTS_ENABLED", False),
            streaming_enabled=_env_bool("NELLY_TTS_STREAMING_ENABLED", True),
            tts_base_url=os.getenv("NELLY_TTS_BASE_URL", "http://127.0.0.1:8765").rstrip("/"),
            tts_model=os.getenv("NELLY_TTS_MODEL", "voicetut-yasmin"),
            default_voice=os.getenv("NELLY_TTS_DEFAULT_VOICE", "yasmin"),
            asr_language=os.getenv("NELLY_ASR_LANGUAGE", "Arabic"),
            asr_timeout=_env_positive("NELLY_ASR_TIMEOUT_SECONDS", 300),
            tts_timeout=_env_positive("NELLY_TTS_TIMEOUT_SECONDS", 180),
            sample_rate_hz=_env_positive_int("NELLY_TTS_SAMPLE_RATE_HZ", 24000),
            channels=_env_positive_int("NELLY_TTS_CHANNELS", 1),
            sample_width_bytes=_env_positive_int("NELLY_TTS_SAMPLE_WIDTH_BYTES", 2),
            max_audio_duration_seconds=_env_positive_int("NELLY_ASR_MAX_DURATION_SECONDS", 60),
            tts_concurrency=_env_positive_int("NELLY_TTS_CONCURRENCY", 1),
        )


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_positive(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
        return value if value > 0 else default
    except ValueError:
        return default


def _env_positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        return value if value > 0 else default
    except ValueError:
        return default


def validate_transcript_event(event: Any) -> dict[str, Any]:
    if not isinstance(event, dict):
        raise TranscriptError("ASR returned an invalid transcript event")
    if event.get("event_type") != "user.transcript":
        raise TranscriptError("ASR returned an unsupported event type")
    if event.get("schema_version") != "1.0":
        raise TranscriptError("ASR returned an unsupported event version")
    if event.get("status") != "ok":
        raise TranscriptError("ASR did not produce a successful transcript")
    if event.get("is_final") is not True:
        raise TranscriptError("ASR transcript is not final")
    for field in ("original_text", "normalized_text"):
        if not isinstance(event.get(field), str) or not event[field].strip():
            raise TranscriptError("ASR returned an empty transcript")
    if not isinstance(event.get("language"), str) or not event["language"].strip():
        raise TranscriptError("ASR transcript has no language")
    if not isinstance(event.get("source"), dict) or not isinstance(event.get("normalization"), dict):
        raise TranscriptError("ASR transcript is missing provenance metadata")
    if "review_candidates" in event["normalization"] and not isinstance(event["normalization"]["review_candidates"], list):
        raise TranscriptError("ASR normalization metadata is invalid")
    if "context" in event and not isinstance(event["context"], dict):
        raise TranscriptError("ASR context metadata is invalid")
    return event


def inspect_input_wav(path: str | Path, *, max_duration_seconds: int = 60) -> dict[str, Any]:
    """Validate the packaged runner's demonstrated input format: PCM, mono, 48 kHz, 16-bit WAV."""
    audio = Path(path)
    try:
        with wave.open(str(audio), "rb") as wav:
            info = {"channels": wav.getnchannels(), "sample_width_bytes": wav.getsampwidth(),
                    "sample_rate_hz": wav.getframerate(), "frames": wav.getnframes(),
                    "compression": wav.getcomptype()}
    except (OSError, wave.Error, EOFError) as exc:
        raise ASRError("Voice input is not a valid PCM WAV file") from exc
    if (info["channels"] != 1 or info["sample_width_bytes"] != 2
            or info["sample_rate_hz"] != 48000 or info["compression"] != "NONE"):
        raise ASRError("Voice input must be mono 48 kHz 16-bit PCM WAV")
    duration = info["frames"] / info["sample_rate_hz"]
    if info["frames"] <= 0 or duration > max_duration_seconds:
        raise ASRError("Voice input is empty or exceeds the duration limit")
    info["duration_seconds"] = duration
    return info


def _serialize_asr(function):
    def run(self, *args, **kwargs):
        if not _ASR_SLOT.acquire(timeout=self.config.asr_timeout):
            raise ASRError("Another QwenCleo transcription is in progress")
        try:
            return function(self, *args, **kwargs)
        finally:
            _ASR_SLOT.release()
    return run


def _serialize_tts_stream(function):
    def run(self, *args, **kwargs):
        with self._generation_slot():
            yield from function(self, *args, **kwargs)
    return run


class QwenCleoASR:
    """Invoke the package runner into a unique directory so old events cannot leak in."""

    def __init__(self, config: VoiceConfig | None = None, runner=None, http=requests):
        self.config = config or VoiceConfig.from_env()
        self.runner = runner or subprocess.run
        self.http = http
        self.timings: dict[str, Any] = {}

    def persistent_readiness(self) -> dict[str, Any]:
        """Report the external server/model state without claiming weights are loaded."""
        if not self.config.asr_base_url:
            return {"configured": False, "ready": False, "model_available": False,
                    "model_loaded": False}
        try:
            health = self.http.get(self.config.asr_base_url + "/health", timeout=2)
            health.raise_for_status()
            health_payload = health.json()
            models_response = self.http.get(self.config.asr_base_url + "/v1/models", timeout=2)
            models_response.raise_for_status()
            models = models_response.json().get("data", [])
            model = next((item for item in models if item.get("id") == self.config.asr_model_id
                          and item.get("configured", True) is not False), None)
            ready = isinstance(health_payload, dict) and health_payload.get("status") == "ok" and model is not None
            return {"configured": True, "ready": ready, "model_available": model is not None,
                    "model_loaded": bool(model and model.get("loaded")),
                    "base_url": self.config.asr_base_url, "model": self.config.asr_model_id}
        except (requests.RequestException, ValueError, AttributeError):
            return {"configured": True, "ready": False, "model_available": False,
                    "model_loaded": False, "base_url": self.config.asr_base_url,
                    "model": self.config.asr_model_id}

    @_serialize_asr
    def transcribe(self, audio_path: str | Path, *, language: str | None = None,
                   active_project: str | None = None, active_application: str | None = None,
                   validated_wav_info: dict[str, Any] | None = None) -> dict[str, Any]:
        total_started = time.perf_counter()
        if not self.config.asr_enabled:
            raise ASRError("Voice input is disabled")
        validation_started = time.perf_counter()
        audio = Path(audio_path).expanduser().resolve()
        if audio.suffix.lower() != ".wav" or not audio.is_file() or audio.stat().st_size < 12:
            raise ASRError("Voice input must be an existing WAV file")
        if audio.stat().st_size > _env_positive_int("NELLY_ASR_MAX_AUDIO_MB", 100) * 1024 * 1024:
            raise ASRError("Voice input is too large")
        if validated_wav_info is None:
            inspect_input_wav(audio, max_duration_seconds=self.config.max_audio_duration_seconds)
        audio_validation_ms = _elapsed_ms(validation_started)
        package = self.config.package_root
        script = package / "tools" / "run_qwencleo_asr.ps1"
        if not script.is_file():
            raise ASRError("The QwenCleo runner is unavailable")
        lang = language or self.config.asr_language
        if lang not in {"Arabic", "English"}:
            raise ASRError("Unsupported ASR language")
        if self.config.asr_base_url:
            try:
                event, runtime_ms, adapter_ms, normalization_ms = self._transcribe_persistent(
                    audio, lang, active_project, active_application)
                event_started = time.perf_counter()
                event = validate_transcript_event(event)
                event_validation_ms = _elapsed_ms(event_started)
                self.timings = _asr_timings(audio_validation_ms, runtime_ms, adapter_ms,
                                            normalization_ms,
                                            event_validation_ms, total_started, "persistent")
                return event
            except requests.ConnectionError:
                # A refused local connection means the external worker is down. Keep
                # the proven CLI path as recovery; timeouts/HTTP errors do not spawn
                # a second model while the server may still be busy or loading.
                pass
        request_id = uuid.uuid4().hex
        runtime_started = time.perf_counter()
        try:
            with tempfile.TemporaryDirectory(prefix=f"nelly-asr-{request_id}-") as tmp:
                work = Path(tmp)
                raw = work / "transcript.txt"
                normalized = work / "transcript.normalized.txt"
                event_path = work / "transcript.event.json"
                timing_path = work / "transcript.timing.json"
                command = ["powershell.exe", "-NoProfile", "-File", str(script),
                           "-AudioPath", str(audio), "-Language", lang,
                           "-PythonPath", sys.executable,
                           "-TextOutPath", str(raw), "-NormalizedTextPath", str(normalized),
                           "-EventJsonPath", str(event_path), "-TimingOutPath", str(timing_path),
                           "-ActiveProject", active_project or ""]
                if active_application:
                    command += ["-ActiveApplication", active_application]
                try:
                    completed = self.runner(command, cwd=str(package), capture_output=True,
                                            text=True, encoding="utf-8", errors="replace",
                                            timeout=self.config.asr_timeout, check=False)
                except subprocess.TimeoutExpired as exc:
                    raise ASRError("QwenCleo transcription timed out") from exc
                if completed.returncode != 0:
                    if raw.is_file():
                        raw_text = raw.read_text(encoding="utf-8-sig")
                        if raw_text.strip():
                            context = {key: value for key, value in {
                                "active_project": active_project,
                                "active_application": active_application,
                            }.items() if value}
                            event = {
                                "event_type": "user.transcript", "schema_version": "1.0",
                                "source": {"provider": "audio.cpp", "model": "QwenCleo-ASR-GGUF", "mode": "offline"},
                                "original_text": raw_text, "normalized_text": raw_text,
                                "language": lang, "is_final": True,
                                "normalization": {"status": "failed", "changes": [], "review_candidates": []},
                                "context": context, "status": "ok",
                                "error": {"type": "NormalizationError",
                                          "message": "Normalization failed; raw transcript preserved unchanged"},
                            }
                            event_started = time.perf_counter()
                            event = validate_transcript_event(event)
                            self.timings = _asr_timings(
                                audio_validation_ms, _elapsed_ms(runtime_started), None, None,
                                _elapsed_ms(event_started), total_started, "cli")
                            return event
                    raise ASRError(f"QwenCleo transcription failed (exit {completed.returncode})")
                if not event_path.is_file():
                    raise ASRError("QwenCleo did not produce a transcript event")
                try:
                    event = json.loads(event_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ASRError("QwenCleo produced an unreadable transcript event") from exc
                event_started = time.perf_counter()
                event = validate_transcript_event(event)
                event_validation_ms = _elapsed_ms(event_started)
                adapter_timing = raw.with_suffix(".timing.json")
                timing = _read_runner_timing(adapter_timing)
                self.timings = _asr_timings(
                    audio_validation_ms,
                    _optional_timing(timing, "runtime_request_ms") or _elapsed_ms(runtime_started),
                    _optional_timing(timing, "adapter_ms"),
                    _optional_timing(timing, "normalization_ms"),
                    event_validation_ms, total_started, "cli")
                return event
        except VoiceIOError:
            raise
        except OSError as exc:
            raise ASRError("Could not start the QwenCleo runner") from exc

    def _transcribe_persistent(self, audio: Path, language: str,
                               active_project: str | None,
                               active_application: str | None) -> tuple[dict[str, Any], float, float, float | None]:
        """Use the documented audio.cpp server API, then normalize once in-process."""
        base_url = self.config.asr_base_url
        assert base_url is not None
        health = self.http.get(base_url + "/health", timeout=3)
        health.raise_for_status()
        if health.json().get("status") != "ok":
            raise ASRError("QwenCleo ASR server is not ready")
        models_response = self.http.get(base_url + "/v1/models", timeout=3)
        models_response.raise_for_status()
        models = models_response.json().get("data", [])
        model = next((item for item in models if item.get("id") == self.config.asr_model_id
                      and item.get("configured", True) is not False), None)
        if model is None:
            raise ASRError("QwenCleo ASR model is not configured on the persistent server")

        runtime_started = time.perf_counter()
        with audio.open("rb") as source:
            response = self.http.post(
                base_url + "/v1/audio/transcriptions",
                data={"model": self.config.asr_model_id, "language": language},
                files={"file": (audio.name, source, "audio/wav")},
                timeout=self.config.asr_timeout,
            )
        response.raise_for_status()
        payload = response.json()
        raw_text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise ASRError("QwenCleo ASR server returned no transcript text")

        context = {key: value for key, value in {
            "active_project": active_project,
            "active_application": active_application,
        }.items() if value}
        adapter_started = time.perf_counter()
        source_root = self.config.package_root / "src"
        if str(source_root) not in sys.path:
            sys.path.insert(0, str(source_root))
        try:
            from qwencleo_adapter import QwenCleoAdapter
            adapter = QwenCleoAdapter()
            event = adapter.adapt_text(raw_text, context=context, language=language, is_final=True)
            normalization_ms = adapter.last_normalization_ms
        except Exception as exc:
            # Preserve a usable raw transcript when normalization fails. It remains
            # unchanged and the UI labels the normalizer failure before confirmation.
            event = {
                "event_type": "user.transcript", "schema_version": "1.0",
                "source": {"provider": "audio.cpp", "model": "QwenCleo-ASR-GGUF", "mode": "offline"},
                "original_text": raw_text, "normalized_text": raw_text,
                "language": language, "is_final": True,
                "normalization": {"status": "failed", "changes": [], "review_candidates": []},
                "context": context, "status": "ok",
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }
            normalization_ms = None
        return event, _elapsed_ms(runtime_started), _elapsed_ms(adapter_started), normalization_ms


@dataclass(frozen=True)
class VoiceProfile:
    voice_id: str
    voice_ref: Path
    reference_text: str | None = None


class VoiceProfileRegistry:
    """Fixed profile IDs resolved only under the configured package root."""

    def __init__(self, package_root: Path):
        self.root = Path(package_root).resolve()
        self._profiles = {
            "yasmin": (Path("models/voices/presets/yasmin/Yasmin.wav"), None),
            "my_voice": (Path("models/voices/profiles/my_voice/reference.wav"),
                         Path("models/voices/profiles/my_voice/reference.txt")),
        }

    def resolve(self, voice_id: str) -> VoiceProfile:
        if voice_id not in self._profiles:
            raise TTSError("Unknown voice profile")
        audio_rel, text_rel = self._profiles[voice_id]
        audio = (self.root / audio_rel).resolve()
        if not audio.is_relative_to(self.root) or not audio.is_file():
            raise TTSError("Selected voice profile audio is unavailable")
        text = None
        if text_rel:
            transcript = (self.root / text_rel).resolve()
            if not transcript.is_relative_to(self.root) or not transcript.is_file():
                raise TTSError("Selected voice profile transcript is unavailable")
            try:
                text = transcript.read_text(encoding="utf-8-sig").strip()
            except (OSError, UnicodeError) as exc:
                raise TTSError("Selected voice profile transcript is unreadable") from exc
            if not text:
                raise TTSError("Selected voice profile transcript is empty")
        return VoiceProfile(voice_id, audio, text)


class VoiceTutTTS:
    def __init__(self, config: VoiceConfig | None = None, *, http=requests):
        self.config = config or VoiceConfig.from_env()
        self.http = http
        self.profiles = VoiceProfileRegistry(self.config.package_root)
        self._slots = threading.BoundedSemaphore(self.config.tts_concurrency)

    @contextmanager
    def _generation_slot(self):
        if not self._slots.acquire(timeout=self.config.tts_timeout):
            raise TTSError("VoiceTut is busy; retry shortly")
        try:
            yield
        finally:
            self._slots.release()

    def health(self) -> dict[str, Any]:
        """Check readiness of the externally managed VoiceTut process."""
        try:
            response = self.http.get(self.config.tts_base_url + "/health", timeout=self.config.tts_timeout)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise TTSError("VoiceTut is unavailable or not ready") from exc
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise TTSError("VoiceTut is unavailable or not ready")
        return payload

    def readiness(self) -> dict[str, Any]:
        """A healthy process is not ready unless the configured model is registered."""
        health = self.health()
        try:
            response = self.http.get(self.config.tts_base_url + "/v1/models", timeout=3)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise TTSError("VoiceTut model list is unavailable") from exc
        models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(models, list):
            raise TTSError("VoiceTut returned an invalid model list")
        model = next((item for item in models if isinstance(item, dict) and
                      item.get("id") == self.config.tts_model and item.get("configured", True) is not False), None)
        if model is None:
            raise TTSError(f"VoiceTut model {self.config.tts_model} is not available")
        return {"health": health, "model": model}

    def _payload(self, text: str, voice_id: str, *, streaming: bool) -> dict[str, Any]:
        if not self.config.tts_enabled:
            raise TTSError("Voice output is disabled")
        if not isinstance(text, str) or not text.strip():
            raise TTSError("There is no response text to synthesize")
        if len(text) > 20000:
            raise TTSError("Response text is too long for speech synthesis")
        profile = self.profiles.resolve(voice_id)
        payload: dict[str, Any] = {"model": self.config.tts_model, "input": text,
                                   "response_format": "pcm" if streaming else "wav"}
        # Yasmin is the server's configured default preset. Personal voice paths stay local
        # and are sent only to the loopback TTS endpoint when explicitly selected.
        if voice_id == "my_voice":
            host = urlsplit(self.config.tts_base_url).hostname or ""
            try:
                local = host.lower() == "localhost" or ipaddress.ip_address(host).is_loopback
            except ValueError:
                local = False
            if not local:
                raise TTSError("Personal voice profiles require a local VoiceTut server")
            payload["voice_ref"] = str(profile.voice_ref)
            payload["reference_text"] = profile.reference_text
            payload["language"] = "arz"
        if streaming:
            payload["stream_format"] = "sse"
            payload["options"] = {"speed": 0.9, "num_inference_steps": 32,
                                  "text_chunk_size": 80, "text_chunk_mode": "tag_aware"}
        return payload

    def synthesize_wav(self, text: str, voice_id: str | None = None) -> bytes:
        payload = self._payload(text, voice_id or self.config.default_voice, streaming=False)
        with self._generation_slot():
            try:
                response = self.http.post(self.config.tts_base_url + "/v1/audio/speech", json=payload,
                                          timeout=self.config.tts_timeout)
                response.raise_for_status()
                data = response.content
            except requests.RequestException as exc:
                raise TTSError("VoiceTut is unavailable") from exc
        if not data or not data.startswith(b"RIFF") or b"WAVE" not in data[:16]:
            raise TTSError("VoiceTut returned invalid WAV audio")
        try:
            with wave.open(io.BytesIO(data), "rb") as wav:
                valid = (wav.getcomptype() == "NONE"
                         and wav.getnchannels() == self.config.channels
                         and wav.getsampwidth() == self.config.sample_width_bytes
                         and wav.getframerate() == self.config.sample_rate_hz
                         and wav.getnframes() > 0)
        except (wave.Error, EOFError) as exc:
            raise TTSError("VoiceTut returned invalid WAV audio") from exc
        if not valid:
            raise TTSError("VoiceTut returned WAV audio with an unsupported format")
        return data

    @_serialize_tts_stream
    def stream_pcm(self, text: str, voice_id: str | None = None,
                   *, session_id: str, turn_id: str,
                   cancelled: Callable[[], bool] | None = None) -> Iterator[dict[str, Any]]:
        payload = self._payload(text, voice_id or self.config.default_voice, streaming=True)
        if not self.config.streaming_enabled:
            raise TTSError("Voice streaming is disabled")
        try:
            with self.http.post(self.config.tts_base_url + "/v1/audio/speech", json=payload,
                                timeout=self.config.tts_timeout, stream=True) as response:
                response.raise_for_status()
                yield {"event": "assistant.audio.started", "session_id": session_id,
                       "turn_id": turn_id, "format": "pcm_s16le",
                       "sample_rate_hz": self.config.sample_rate_hz,
                       "channels": self.config.channels,
                       "sample_width_bytes": self.config.sample_width_bytes}
                index = 0
                completed = False
                current_event = None
                for raw_line in response.iter_lines(decode_unicode=True):
                    if cancelled and cancelled():
                        raise AudioCancelled("Audio delivery was cancelled")
                    if not raw_line:
                        current_event = None
                        continue
                    line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        current_event = line[6:].strip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    try:
                        item = json.loads(line[5:].strip())
                    except json.JSONDecodeError as exc:
                        raise TTSError("VoiceTut sent malformed stream data") from exc
                    kind = item.get("type") or current_event
                    if kind == "speech.audio.delta":
                        encoded = item.get("audio")
                        if not isinstance(encoded, str) or len(encoded) > (MAX_PCM_CHUNK_BYTES * 4 // 3) + 8:
                            raise TTSError("VoiceTut sent an invalid audio chunk")
                        try:
                            audio = base64.b64decode(encoded, validate=True)
                        except (ValueError, binascii.Error) as exc:
                            raise TTSError("VoiceTut sent invalid base64 audio") from exc
                        if not audio or len(audio) > MAX_PCM_CHUNK_BYTES or len(audio) % self.config.sample_width_bytes:
                            raise TTSError("VoiceTut sent an empty, misaligned, or oversized audio chunk")
                        index += 1
                        yield {"event": "assistant.audio.chunk", "session_id": session_id,
                               "turn_id": turn_id, "sequence": index, "audio": audio}
                    elif kind == "speech.audio.done":
                        completed = True
                        break
                    elif kind == "error" or str(kind).endswith(".error"):
                        raise TTSError("VoiceTut reported a synthesis error")
                    else:
                        raise TTSError("VoiceTut sent an unsupported stream event")
                if not completed:
                    raise TTSError("VoiceTut stream ended before completion")
                yield {"event": "assistant.audio.completed", "session_id": session_id,
                       "turn_id": turn_id, "chunks": index}
        except requests.RequestException as exc:
            raise TTSError("VoiceTut stream was interrupted") from exc
