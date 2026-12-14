# Voice input and output

The current Orchestrator is a Python CLI backed by one LangGraph. Typed messages call `Session.submit`; WAV messages call `Session.submit_audio`, which validates a `user.transcript` v1.0 event and then seeds the same graph path with its `normalized_text`. The state retains the exact `original_text`, normalization metadata, source, language, and caller-supplied context. Context is metadata only; it is not verified desktop state and does not authorize an action. The existing planning, approval, safety, and execution nodes remain in control.

## ASR

`gateway.voice_io.QwenCleoASR` invokes `tools/run_qwencleo_asr.ps1` from the configured Voice Agent package. Each request gets a private temporary directory and explicit raw, normalized, and event output paths, so filename reuse and stale event files cannot supply a transcript. Only UTF-8 JSON with event type `user.transcript`, version `1.0`, status `ok`, finality, non-empty original/normalized text, language, source, and normalization metadata is accepted. The package's PowerShell/audio.cpp runner is Windows-only. Audio files are limited to WAV and 100 MiB by default.

## TTS and voice profiles

`gateway.voice_io.VoiceTutTTS` calls the VoiceTut service. `/api/voice/readiness` is ready only when `/health` succeeds and `/v1/models` contains the configured model. WAV synthesis is available from `/api/voice/synthesize`; streaming returns ordered PCM events with session/turn IDs. A failed synthesis leaves the text report available.

The frontend greeting is a static system-authored message rendered as soon as a new session opens. It does not call the planner or ASR. The browser stores the session greeting marker so reconnects and refreshes do not repeat it. Speaking is separate and optional; it uses Yasmin, and the text remains visible when VoiceTut is unavailable.

Profiles are fixed IDs: `yasmin` uses the persistent server's configured Yasmin preset, and `my_voice` resolves the local reference WAV and exact UTF-8 reference transcript beneath the package root. Personal voice synthesis is restricted to loopback TTS URLs. No user-supplied filesystem path is accepted as a profile.

## Configuration

| Variable | Default | Purpose |
|---|---:|---|
| `NELLY_VOICE_PACKAGE_ROOT` | sibling `Nelly Voice agent` directory | Trusted package root for runner and voice assets |
| `NELLY_ASR_ENABLED` | `1` | Enable QwenCleo voice input |
| `NELLY_ASR_BASE_URL` | empty (CLI fallback) | Optional persistent audio.cpp ASR server; `Start-NELLY.ps1` starts the packaged CPU server on loopback port 8766 |
| `NELLY_ASR_MODEL_ID` | `qwencleo-asr` | Model ID configured for the persistent QwenCleo server |
| `NELLY_ASR_LANGUAGE` | `Arabic` | Default language (`Arabic` or `English`) |
| `NELLY_ASR_TIMEOUT_SECONDS` | `300` | Runner timeout |
| `NELLY_ASR_MAX_AUDIO_MB` | `100` | Maximum WAV input size |
| `NELLY_ASR_MAX_DURATION_SECONDS` | `60` | Maximum WAV duration |
| `NELLY_TTS_ENABLED` | `0` | Enable VoiceTut synthesis |
| `NELLY_TTS_BASE_URL` | `http://127.0.0.1:8765` | Existing VoiceTut server URL |
| `NELLY_TTS_MODEL` | `voicetut-yasmin` | VoiceTut model ID |
| `NELLY_TTS_DEFAULT_VOICE` | `yasmin` | Default profile (`yasmin` or `my_voice`) |
| `NELLY_TTS_STREAMING_ENABLED` | `1` | Enable SSE-to-PCM adapter |
| `NELLY_TTS_TIMEOUT_SECONDS` | `180` | HTTP request/read timeout |
| `NELLY_TTS_CONCURRENCY` | `1` | Maximum concurrent requests to the persistent VoiceTut process |
| `NELLY_TTS_SAMPLE_RATE_HZ` | `24000` | VoiceTut Yasmin output sample rate used for WAV validation and PCM metadata |
| `NELLY_TTS_CHANNELS` | `1` | PCM channel metadata |
| `NELLY_TTS_SAMPLE_WIDTH_BYTES` | `2` | PCM sample-width metadata |
| `NELLY_GREETING_ENABLED` | `1` | Show the opening static welcome message |
| `NELLY_GREETING_TEXT` | Egyptian Arabic default greeting | Text shown at the start of a new session |
| `NELLY_GREETING_SPEAK` | `1` | Synthesize the welcome when VoiceTut is model-ready |
| `NELLY_GREETING_VOICE_ID` | `yasmin` | Welcome voice; `my_voice` is never selected for the greeting |
| `NELLY_WEB_MAX_SESSIONS` | `64` | Maximum in-memory web sessions |
| `NELLY_WEB_ORIGINS` | `http://127.0.0.1:8000,http://localhost:8000` | Additional accepted WebSocket origins |

The current SSE server does not declare PCM format or sample rate in each delta. A real Yasmin WAV response from the installed runtime measured 24 kHz, mono, signed 16-bit PCM; the adapter defaults to that rate and exposes it to the browser. The SSE response itself does not declare a sample rate, so the streaming sample-rate metadata remains inferred from the same model and should be reconfirmed if the server/model changes.

## Run

```powershell
# Typed input remains unchanged
python run.py "explain the API"

# WAV input into the same graph path
python run.py --audio "C:\path\to\input.wav" --language Arabic --active-project NELLY --active-application "VS Code"

# Speak the final public report to a WAV file (with NELLY_TTS_ENABLED=1)
python run.py "explain the API" --audio-out "$env:TEMP\nelly-response.wav" --voice-id yasmin
```

The ASR package includes `audiocpp_server.exe` in runtime 0.9.7. Its installed `--help` documents `/v1/audio/transcriptions`, model residency limits, and idle unloading, and its `qwen3_asr.json` model spec lists the `qwencleo_asr_q8_0` package. `Start-NELLY.ps1` attempts this CPU server on `127.0.0.1:8766` with idle unloading disabled and a one-model residency cap. This runtime initializes the model during server startup and keeps it resident after that. All API workers can use the same external model process; the CLI remains the fallback if the loopback server refuses the connection. Runtime/model-load/inference sub-times are reported as unavailable unless the runtime supplies them; `runtime_request_ms` covers the CLI runtime request, while normalization and validation have separate timers. The persistent process is external to FastAPI and remains available across API restarts. Its PID and log path are printed by the helper. Runtime help exposes no application shutdown endpoint. The helper enforces 1 GiB free host memory after model load; the real server rejected startup because estimated model/runtime memory was 3.59 GiB plus that headroom while the host reported 4.03 GiB available. No ASR weights were loaded and no transcription was run. The launcher therefore falls back to the existing CLI path on this machine.

The ASR runner requires PowerShell and the packaged Windows runtime. `Start-NELLY.ps1` starts the VoiceTut helper automatically when its configured model is not ready; the helper checks for an existing compatible process and never starts a duplicate. It verifies `/health` and `/v1/models` and uses the runtime's confirmed `--config` argument. If `NELLY_CUDA_RUNTIME_DIR` is unset, the launcher checks the active `.venv_perf` interpreter for PyTorch's `torch\\lib` CUDA DLL directory. You can also set `NELLY_CUDA_RUNTIME_DIR` or pass `-CudaRuntimeDirectory` to the helper for a matching CUDA 12 runtime directory. The helper requires `cudart64_12.dll`, `cufft64_11.dll`, and `cublas64_12.dll`; there is no need to copy the Python environment. Use `-TextOnly` to leave TTS disabled.

## Transport and limitations

The FastAPI application is `gateway.web_api:app`. It provides ASR-only raw WAV upload, readiness checks, transcript confirmation into the existing Session, same-origin WebSocket turns, audio retry as WAV, and static frontend hosting. Uploads are streamed into a unique temporary directory and removed after transcription. ASR admission is bounded to one running request and returns `429` while busy; web sessions and WebSocket queues are bounded.

The included browser UI records with `getUserMedia`/AudioWorklet, converts captured audio to mono 48 kHz 16-bit PCM WAV, previews the original and normalized transcript, and requires confirmation before Session submission. It queues ordered WebSocket PCM frames for progressive playback and ignores frames from a previous request ID. Browser automation and physical microphone/output hardware were unavailable, so capture, playback, responsive layout, and RTL rendering have not been verified in a browser.

The WebSocket `audio.cancel` event stops browser playback immediately, clears scheduled buffers, and signals the active SSE consumer. The Python HTTP client checks cancellation between received lines; a blocking read can delay closing the network response. The audio.cpp endpoint does not expose verified model-level inference cancellation. No immediate inference cancellation is claimed. Web sessions bind no approver in headless mode, preserving the graph's safe pause/refusal behavior; a browser approval prompt/resume flow is not implemented yet.

## FastAPI run and verification

Run from the Orchestrator root using the main project's environment. The FastAPI app serves both API and frontend, so no separate frontend server is needed:

```powershell
& .\.venv_perf\Scripts\Activate.ps1
$env:NELLY_VOICE_PACKAGE_ROOT = (Resolve-Path '..\Nelly Voice agent').Path
# Configure any LLM secret through your secret manager or a secure prompt; never echo it.
python -m uvicorn gateway.web_api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Check `GET /api/health` and `GET /api/voice/readiness`. The ASR-only endpoint is `POST /api/voice/transcribe?language=Arabic` with a raw `audio/wav` request body; it does not invoke planning. `POST /api/sessions/{session_id}/turns` accepts text or a confirmed transcript, and `/api/voice/ws` delivers turn events and PCM chunks. `/api/voice/synthesize` returns a WAV for retry.

From the NELLY root, start the UI with `powershell -ExecutionPolicy Bypass -File .\Start-NELLY.ps1`. It starts in dry-run mode, enables QwenCleo ASR, and starts VoiceTut through its checked helper if the configured model is not already ready. It does not require an LLM key for the greeting/text UI, and reports ASR, TTS, LLM, and resolved Safety status independently. `-TextOnly` disables TTS. `-LiveInput` requires a real validated Safety module and fails closed when only Mock is active; the current environment resolves to Mock, so live execution is refused.

Run mocked transport/boundary tests with `python tests\test_voice_io.py` and `python tests\test_voice_api.py`; run the documented regression suite with `python tests\run_all.py`. The real QwenCleo smoke requires the packaged Windows runtime and is not part of the automatic test runner. Real VoiceTut health/model readiness, Orchestrator WAV synthesis, and SSE adapter streaming were verified locally. Browser microphone/playback and full LLM integration remain unverified.

Real smoke commands (run from the Orchestrator root):

```powershell
# Run the real packaged runner over the three supplied WAV fixtures. Prints metadata only.
@'
import time
from pathlib import Path
from gateway.voice_io import QwenCleoASR
root = Path('..') / 'Nelly Voice agent' / 'tests' / 'fixtures' / 'voice_samples'
service = QwenCleoASR()
for name, language in [('nawah_cs_01.wav', 'Arabic'), ('nawah_cs_02.wav', 'Arabic'), ('nawah_en_01.wav', 'English')]:
    started = time.perf_counter()
    event = service.transcribe(root / name, language=language)
    print({'fixture': name, 'event_type': event['event_type'], 'schema_version': event['schema_version'],
           'status': event['status'], 'language': event['language'],
           'original_chars': len(event['original_text']), 'normalized_chars': len(event['normalized_text']),
           'normalization': event['normalization'].get('status'),
           'review_candidates': len(event['normalization'].get('review_candidates', [])),
           'elapsed_seconds': round(time.perf_counter() - started, 2)})
'@ | .\.venv_perf\Scripts\python.exe -

# Check the externally managed server; NELLY does not start it.
Invoke-RestMethod http://127.0.0.1:8765/health
Invoke-RestMethod http://127.0.0.1:8765/v1/models

# Once the server is ready, verify actual Yasmin WAV and SSE adapter responses.
$env:NELLY_TTS_ENABLED = '1'
@'
import time
from gateway.voice_io import VoiceTutTTS
service = VoiceTutTTS()
print('health:', service.health())
wav = service.synthesize_wav('Voice output smoke test.', 'yasmin')
print({'wav_bytes': len(wav), 'riff': wav[:4] == b'RIFF', 'wave': b'WAVE' in wav[:16]})
started = time.perf_counter()
events = list(service.stream_pcm('Voice streaming smoke test.', 'yasmin', session_id='smoke', turn_id='smoke'))
chunks = [event for event in events if event['event'] == 'assistant.audio.chunk']
print({'events': [event['event'] for event in events], 'chunks': len(chunks),
       'pcm_bytes': sum(len(event['audio']) for event in chunks),
       'first_chunk_seconds': round(time.perf_counter() - started, 2) if chunks else None})
'@ | .\.venv_perf\Scripts\python.exe -
```

The SSE server currently omits PCM format metadata, so the configured PCM settings must be checked against actual server documentation/runtime output before treating them as verified. For a browser check, launch the app and verify recording, transcript review/confirmation, streamed playback, cancel/retry, and both RTL Arabic and LTR English in a browser with microphone permission. No browser automation package or installed browser was available in the current environment, so there is no browser test command/result to report.

## Verification record

Mocked service tests live in `tests/test_voice_io.py`; FastAPI transport tests live in `tests/test_voice_api.py`. Run both with `.venv_perf\Scripts\python.exe`. The packaged runner accepts the same 48 kHz mono 16-bit PCM WAV format used by the existing QwenCleo fixtures. VoiceTut real synthesis and API readiness have been smoke-tested; browser playback and physical microphone tests remain unverified.
