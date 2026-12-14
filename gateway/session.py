"""
Session: the user's side of the agent (typed text or a validated voice transcript).

    s = Session()
    out = s.submit("write a note in Notepad")     # -> {"kind": "report", ...}
    s.submit("stop")                              # stop works from another thread / GUI too

What it adds on top of the graph:
  * one session_id for the whole conversation (a new task_id per request)
  * a stop command ("stop", "cancel", "وقف", "الغي" as the WHOLE message) and Ctrl+C
  * when the run ended with a question for the user, the next message is the ANSWER to it
  * a plain end-of-task report that never says "done" unless the state says so
"""
import re
import sys
import threading
import uuid
from time import perf_counter, time

from gateway.gateway import normalize_task
from gateway.report import final_report, render
from graph import control, safety_port
from gateway.performance import PerformanceRecorder, bind_recorder, record_duration

STOP_WORDS = {"stop", "cancel", "abort", "وقف", "قف", "الغي", "الغاء", "إلغاء", "ايقاف", "إيقاف"}
EXIT_WORDS = {"exit", "quit", "خروج", "اخرج"}


def _clean(text: str) -> str:
    return re.sub(r"[\s\.\!\?\؟،,]+", " ", (text or "").strip().lower()).strip()


def parse_command(text: str):
    """'cancel' | 'exit' | None. Only a message that is JUST the command counts, so a request such
    as "open the player and stop the music" is never mistaken for a stop."""
    t = _clean(text)
    if t in STOP_WORDS:
        return "cancel"
    if t in EXIT_WORDS:
        return "exit"
    return None


class Session:
    def __init__(self, graph=None, approver="auto", on_event=None, allow_task=False,
                 on_audio_event=None, on_response=None, asr_service=None, tts_service=None):
        if graph is None:
            from graph.builder import build_graph
            graph = build_graph()
        self.graph = graph
        self.session_id = str(uuid.uuid4())
        self.on_event = on_event
        self.on_audio_event = on_audio_event
        self.on_response = on_response
        self.asr_service = asr_service
        self.tts_service = tts_service
        self._audio_cancel = threading.Event()
        self.history = []                # one report per finished task
        self.recovery = None
        self.pending = None              # {"goal", "question"} while waiting for the user's answer
        self.allow_task = bool(allow_task)   # the user allowed this whole task up front (not delete/send/pay)
        self.running = False
        if approver == "auto":           # a person at the terminal can answer approvals
            approver = safety_port.console_approver if sys.stdin.isatty() else None
        self.approver = approver

    # ------------------------------------------------------------ public
    def submit(self, text: str, *, voice_output=False, voice_id=None) -> dict:
        cmd = parse_command(text)
        if cmd == "exit":
            return {"kind": "exit"}
        if cmd == "cancel":
            if self.running:
                control.cancel()
                return {"kind": "info", "text": "stopping after the current action"}
            self.pending = None
            return {"kind": "info", "text": "nothing is running"}
        if not (text or "").strip():
            return {"kind": "info", "text": "empty message"}

        goal = text.strip()
        low = goal.lower()
        for prefix in ("allow:", "/allow "):                  # the user's own words, never the model's
            if low.startswith(prefix):
                goal = goal[len(prefix):].strip()
                text = goal
                self.allow_task = True
                break
        if not goal:
            return {"kind": "info", "text": "allow: needs a task after it"}
        if self.pending:                 # the user is answering our question
            q = self.pending
            self.pending = None
            goal = f"{q['goal']} (Question asked: {q['question']} Answer from the user: {goal})"
        return self._run(goal, shown=text.strip(), voice_output=voice_output, voice_id=voice_id)

    def submit_audio(self, audio_path, *, language=None, active_project=None,
                     active_application=None, voice_output=False, voice_id=None) -> dict:
        """Transcribe a WAV and route its event into the same graph path as typed input."""
        if self.asr_service is None:
            from gateway.voice_io import QwenCleoASR
            self.asr_service = QwenCleoASR()
        try:
            event = self.asr_service.transcribe(
                audio_path, language=language, active_project=active_project,
                active_application=active_application)
            return self.submit_transcript(event, voice_output=voice_output, voice_id=voice_id)
        except Exception as exc:
            from gateway.voice_io import VoiceIOError
            if isinstance(exc, VoiceIOError):
                return {"kind": "info", "text": str(exc), "error": type(exc).__name__}
            raise

    def submit_transcript(self, event: dict, *, confirmed_text=None, voice_output=False, voice_id=None) -> dict:
        """Validate and submit normalized transcript text without re-normalizing it."""
        from gateway.voice_io import validate_transcript_event
        try:
            event = validate_transcript_event(event)
        except Exception as exc:
            from gateway.voice_io import VoiceIOError
            if isinstance(exc, VoiceIOError):
                return {"kind": "info", "text": str(exc), "error": type(exc).__name__}
            raise
        language = {"Arabic": "ar", "English": "en"}.get(event["language"], event["language"])
        if confirmed_text is not None and (not isinstance(confirmed_text, str) or not confirmed_text.strip()):
            return {"kind": "info", "text": "Confirmed transcript must not be empty", "error": "TranscriptError"}
        selected_text = confirmed_text if confirmed_text is not None else event["normalized_text"]
        state = normalize_task(selected_text, source="voice", session_id=self.session_id,
                               language=language, transcript_event=event)
        state.update({"transcript_normalized": event["normalized_text"],
                      "transcript_confirmed": selected_text,
                      "transcript_user_edited": selected_text != event["normalized_text"]})
        return self._run(state["goal"], shown=event["normalized_text"],
                         seed=state, voice_output=voice_output, voice_id=voice_id)

    def cancel(self):
        """For a GUI or a voice command: stop the next action."""
        control.cancel()

    def cancel_audio(self):
        """Stop client-side delivery and close the active SSE request where possible."""
        self._audio_cancel.set()

    def retry_failed_task(self, task_id: str) -> dict:
        """Start a new attempt only when the failed attempt dispatched no desktop actions."""
        recovery = self.recovery
        if not recovery or recovery.get("task_id") != task_id or not recovery.get("safe_to_retry"):
            return {"kind": "info", "text": "This task cannot be safely retried from its saved state."}
        wait = recovery.get("retry_after_at", 0) - time()
        if wait > 0:
            return {"kind": "info", "text": f"Retry is available in {int(wait + 0.99)} seconds.",
                    "retry_after_seconds": int(wait + 0.99)}
        seed = dict(recovery["seed"])
        seed["task_id"] = str(uuid.uuid4())
        seed["retry_of"] = task_id
        self.recovery = None
        return self._run(recovery["goal"], shown=recovery["goal"], seed=seed)

    # ------------------------------------------------------------ run
    def _run(self, goal: str, shown: str, *, seed=None, voice_output=False, voice_id=None) -> dict:
        control.reset()
        init = seed or normalize_task(goal, source="text", session_id=self.session_id)
        if voice_id:
            init["voice_id"] = voice_id
        config = {"configurable": {"thread_id": init["task_id"]}}
        self.running = True
        recorder = PerformanceRecorder(init["task_id"])          # timings only: no prompt, screen text or key
        started = perf_counter()
        with bind_recorder(recorder):
            safety_port.grant_task(self.allow_task)
            try:
                from vision import vision_adapter                   # noqa: PLC0415
                vision_adapter.warmup_async()                       # models load while the planner thinks
                with safety_port.bind_approver(self.approver):
                    for event in self.graph.stream(init, config=config):
                        if self.on_event:
                            self.on_event(event)
                final = dict(self.graph.get_state(config).values)
            except KeyboardInterrupt:
                control.cancel()
                final = {**init, "status": "cancelled", "cancelled": True}
            finally:
                self.running = False
                safety_port.grant_task(False)
                record_duration("task.total", (perf_counter() - started) * 1000)
            final["performance"] = recorder.snapshot()

        final.setdefault("language", init["language"])
        report = final_report(final)
        report["task_id"] = init["task_id"]
        if report["needs_user"]:
            self.pending = {"goal": goal, "question": report["question"]}   # a retry keeps the permission
        else:
            self.allow_task = False
        self.history.append(report)
        provider_failure = final.get("provider_failure") or {}
        safe_to_retry = bool(provider_failure and not (final.get("actions") or []))
        if safe_to_retry:
            delay = final.get("retry_after_seconds")
            self.recovery = {"task_id": init["task_id"], "goal": goal, "seed": dict(init),
                             "safe_to_retry": True, "status": provider_failure.get("status"),
                             "retry_after_at": time() + max(0, delay or 0)}
        elif provider_failure:
            self.recovery = {"task_id": init["task_id"], "goal": goal, "seed": dict(init),
                             "safe_to_retry": False, "status": provider_failure.get("status"),
                             "retry_after_at": 0}
        rendered = render(report)
        result = {"kind": "report", "report": report, "text": rendered, "state": final}
        if self.on_response:
            self.on_response({"report": report, "text": rendered, "task_id": init["task_id"]})
        if voice_output:
            audio = self._deliver_voice(rendered, final, voice_id=voice_id)
            if audio is not None:
                result["audio_wav"] = audio
        return result

    def _deliver_voice(self, text, state, *, voice_id=None):
        """Synthesize only the public final report; text remains authoritative on failures."""
        from gateway.voice_io import AudioCancelled, VoiceTutTTS
        service = self.tts_service or VoiceTutTTS()
        selected = voice_id or service.config.default_voice
        turn_id = state["task_id"]
        if self.on_audio_event and service.config.streaming_enabled:
            self._audio_cancel.clear()
            stream = service.stream_pcm(text, selected, session_id=self.session_id, turn_id=turn_id,
                                        cancelled=self._audio_cancel.is_set)
            try:
                for event in stream:
                    self.on_audio_event(event)
                state["audio_delivery"] = "streamed"
            except AudioCancelled:
                state["audio_delivery"] = "cancelled"
                try:
                    self.on_audio_event({"event": "assistant.audio.cancelled", "session_id": self.session_id,
                                         "turn_id": turn_id})
                except Exception:
                    pass
            except Exception:
                state["audio_delivery"] = "failed"
                try:
                    self.on_audio_event({"event": "assistant.audio.failed", "session_id": self.session_id,
                                         "turn_id": turn_id, "error": "Audio delivery was interrupted"})
                except Exception:
                    pass  # disconnected consumers cannot receive the failure event
            finally:
                stream.close()
        else:
            try:
                audio = service.synthesize_wav(text, selected)
                state["audio_delivery"] = "wav_generated"
                return audio
            except Exception:
                state["audio_delivery"] = "failed"
                if self.on_audio_event:
                    try:
                        self.on_audio_event({"event": "assistant.audio.failed", "session_id": self.session_id,
                                             "turn_id": turn_id, "error": "Voice synthesis failed"})
                    except Exception:
                        pass
        return None
