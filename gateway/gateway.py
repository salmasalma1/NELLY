"""
Task Gateway — turns what the user said or typed into a TaskRequest, and (for voice) into text.

The returned TaskRequest IS the seed AgentState, so every key the graph reads on its first node
must already exist here.
"""
import re
import uuid
from typing import Dict, Optional


def detect_language(text: str) -> str:
    """'ar' when most letters are Arabic, else 'en'. Used to answer in the user's language."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    arabic = sum(1 for c in letters if "؀" <= c <= "ۿ")
    return "ar" if arabic * 2 >= len(letters) else "en"


def normalize_task(text: str, source: str = "text", session_id: str = None,
                   task_id: str = None, language: Optional[str] = None,
                   transcript_event: Optional[dict] = None) -> Dict:
    """Entry point for the Orchestrator. `text` is typed text or a confirmed voice transcript."""
    if not text or not text.strip():
        raise ValueError("empty task")
    text = re.sub(r"\s+", " ", text).strip()
    state = {
        "task_id": task_id or str(uuid.uuid4()),
        "session_id": session_id or str(uuid.uuid4()),
        "goal": text,
        "task_source": source,  # voice | text
        "language": language or detect_language(text),
        "status": "planning",
        "current_step": 0,
        "current_node_idx": 0,
        "nodes": [],
        "sub_results": [],
    }
    if transcript_event is not None:
        state.update({
            "transcript_original": transcript_event["original_text"],
            "transcript_normalization": transcript_event["normalization"],
            "voice_source": transcript_event["source"],
            "voice_context": transcript_event.get("context", {}),
            "input_language": transcript_event["language"],
        })
    return state


def transcribe(audio_path: str, **kwargs) -> dict:
    """Return the validated transcript event from the configured QwenCleo service."""
    from gateway.voice_io import QwenCleoASR
    return QwenCleoASR().transcribe(audio_path, **kwargs)
