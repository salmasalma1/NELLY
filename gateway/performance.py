"""Lightweight, privacy-safe per-task performance instrumentation.

The recorder stores timings and small allow-listed metadata only. It never stores prompts,
model responses, screenshots, OCR text, API keys, or arbitrary exception messages.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import perf_counter
from typing import Any, Iterator


_ACTIVE: ContextVar["PerformanceRecorder | None"] = ContextVar("nelly_performance_recorder", default=None)
_COMPONENT: ContextVar[str | None] = ContextVar("nelly_performance_component", default=None)
_ATTRIBUTION: ContextVar[dict[str, str]] = ContextVar("nelly_performance_attribution", default={})
_SAFE_META_KEYS = {
    "model", "provider_host", "sdk_retries", "timeout_s", "reasoning_effort", "error_type", "node_index",
    "action_type", "mode", "attempt", "retry_count", "node_id", "step_id",
}


class PerformanceRecorder:
    """Thread-safe event collector for one task execution."""

    def __init__(self, task_id: str | None = None) -> None:
        self.task_id = task_id
        self._events: list[dict[str, Any]] = []
        self._lock = Lock()

    def record(self, name: str, duration_ms: float, outcome: str = "ok",
               component: str | None = None, metadata: dict | None = None,
               started_at: datetime | None = None, ended_at: datetime | None = None) -> None:
        ended_at = ended_at or datetime.now(timezone.utc)
        started_at = started_at or ended_at - timedelta(milliseconds=max(0.0, float(duration_ms)))
        event: dict[str, Any] = {
            "name": str(name),
            "duration_ms": round(max(0.0, float(duration_ms)), 2),
            "outcome": str(outcome),
            "execution_id": self.task_id,
            "start_time": started_at.astimezone(timezone.utc).isoformat(),
            "end_time": ended_at.astimezone(timezone.utc).isoformat(),
        }
        if component:
            event["component"] = component
        if metadata:
            safe = {
                str(k): v for k, v in metadata.items()
                if k in _SAFE_META_KEYS and isinstance(v, (str, int, float, bool, type(None)))
            }
            if safe:
                event["metadata"] = safe
        with self._lock:
            event["sequence"] = len(self._events) + 1
            self._events.append(event)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            events = [dict(e, metadata=dict(e.get("metadata") or {})) for e in self._events]
        groups: dict[str, list[dict]] = defaultdict(list)
        for event in events:
            key = f"{event.get('component') or 'system'}.{event['name']}"
            groups[key].append(event)
        summary = {
            key: {
                "count": len(rows),
                "total_ms": round(sum(r["duration_ms"] for r in rows), 2),
                "max_ms": round(max(r["duration_ms"] for r in rows), 2),
                "errors": sum(r["outcome"] != "ok" for r in rows),
            }
            for key, rows in sorted(groups.items())
        }
        return {
            "schema": "nelly.performance.v1",
            "task_id": self.task_id,
            "event_count": len(events),
            "events": events,
            "summary": summary,
        }


@contextmanager
def bind_recorder(recorder: PerformanceRecorder) -> Iterator[PerformanceRecorder]:
    token = _ACTIVE.set(recorder)
    try:
        yield recorder
    finally:
        _ACTIVE.reset(token)


@contextmanager
def component(name: str) -> Iterator[None]:
    token = _COMPONENT.set(str(name))
    try:
        yield
    finally:
        _COMPONENT.reset(token)


@contextmanager
def attribution(*, node_id: str | None = None, step_id: str | None = None) -> Iterator[None]:
    """Attach opaque node/step IDs to nested timing events, never their user-provided labels."""
    current = dict(_ATTRIBUTION.get())
    if node_id is not None:
        current["node_id"] = str(node_id)
    if step_id is not None:
        current["step_id"] = str(step_id)
    token = _ATTRIBUTION.set(current)
    try:
        yield
    finally:
        _ATTRIBUTION.reset(token)


def record_duration(name: str, duration_ms: float, outcome: str = "ok",
                    metadata: dict | None = None) -> None:
    recorder = _ACTIVE.get()
    if recorder is not None:
        recorder.record(name, duration_ms, outcome, _COMPONENT.get(), {**_ATTRIBUTION.get(), **(metadata or {})})


@contextmanager
def timed(name: str, metadata: dict | None = None) -> Iterator[None]:
    started = perf_counter()
    started_at = datetime.now(timezone.utc)
    outcome = "ok"
    extra = dict(metadata or {})
    extra = {**_ATTRIBUTION.get(), **extra}
    try:
        yield
    except Exception as exc:
        outcome = "error"
        extra["error_type"] = type(exc).__name__
        raise
    finally:
        recorder = _ACTIVE.get()
        if recorder is not None:
            recorder.record(name, (perf_counter() - started) * 1000, outcome, _COMPONENT.get(), extra,
                            started_at=started_at, ended_at=datetime.now(timezone.utc))
