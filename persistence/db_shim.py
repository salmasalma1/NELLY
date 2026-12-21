
"""
Local schema-v2 checkpoint store.

Preserves the checkpoint API while storing data in the canonical NELLY
application database.

All persisted checkpoint data passes through the privacy redactor.
"""

import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_path():
    from persistence.action_store import database_path
    return database_path()


def _connect(path):
    connection = sqlite3.connect(path, timeout=10)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(path=None):
    path = path or _default_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    from persistence.migrate import migrate_database
    migrate_database(path)

    return path


def _json(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def _safe_status(status):
    allowed = {
        "pending",
        "running",
        "awaiting_approval",
        "succeeded",
        "verified",
        "failed",
        "needs_input",
        "cancelled",
        "dry_run",
        "superseded",
        "denied",
        "skipped",
    }

    if not isinstance(status, str) or status not in allowed:
        raise ValueError(f"Unsupported checkpoint step status: {status!r}")

    return status

def save_checkpoint(state, path=None):
    """Persist one redacted AgentState snapshot and safe node metadata."""

    if not isinstance(state, dict):
        raise TypeError("save_checkpoint() expects a dictionary")

    from persistence.redact import redact

    # Sanitize once, then use this snapshot for every database write.
    safe_state = redact(state)

    path = init_db(path)

    checkpoint_id = (
        safe_state.get("saved_checkpoint_id") or str(uuid.uuid4())
    )
    now = _now()

    task_id = safe_state.get("task_id")
    session_id = safe_state.get("session_id")
    step_number = int(safe_state.get("current_node_idx") or 0)

    with closing(_connect(path)) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO checkpoints (
                    checkpoint_id,
                    session_id,
                    task_id,
                    step_number,
                    agent_state_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(checkpoint_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    task_id = excluded.task_id,
                    step_number = excluded.step_number,
                    agent_state_json = excluded.agent_state_json,
                    created_at = excluded.created_at
                """,
                (
                    checkpoint_id,
                    session_id,
                    task_id,
                    step_number,
                    _json(safe_state),
                    now,
                ),
            )

            # Preserve executed step metadata without storing raw text.
            last_result = safe_state.get("last_sub_result") or {}

            if not isinstance(last_result, dict):
                last_result = {}

            steps = last_result.get("steps_done") or []

            for index, step in enumerate(steps):
                if not isinstance(step, dict):
                    continue

                target = step.get("target") or {}

                if not isinstance(target, dict):
                    target = {}

                node_id = f"checkpoint:{checkpoint_id}:step:{index}"

                existing = connection.execute(
                    """
                    SELECT id
                    FROM nodes
                    WHERE checkpoint_id = ? AND node_id = ?
                    LIMIT 1
                    """,
                    (checkpoint_id, node_id),
                ).fetchone()

                bbox = target.get("bbox_norm")

                node_values = (
                    task_id,
                    checkpoint_id,
                    node_id,
                    f"Executed step {index + 1}",
                    None,
                    last_result.get("app"),
                    _safe_status(step.get("status")),
                    _json(bbox) if bbox else None,
                    target.get("confidence"),
                    (safe_state.get("grounding") or {}).get("vision_source"),
                    now,
                )

                if existing:
                    connection.execute(
                        """
                        UPDATE nodes
                        SET
                            task_id = ?,
                            node_name = ?,
                            description = ?,
                            app = ?,
                            status = ?,
                            bbox_norm = ?,
                            confidence = ?,
                            source = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            node_values[0],
                            node_values[3],
                            node_values[4],
                            node_values[5],
                            node_values[6],
                            node_values[7],
                            node_values[8],
                            node_values[9],
                            node_values[10],
                            existing[0],
                        ),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO nodes (
                            task_id,
                            checkpoint_id,
                            node_id,
                            round,
                            node_name,
                            description,
                            app,
                            status,
                            bbox_norm,
                            confidence,
                            source,
                            created_at,
                            updated_at
                        )
                        VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            node_values[0],
                            node_values[1],
                            node_values[2],
                            node_values[3],
                            node_values[4],
                            node_values[5],
                            node_values[6],
                            node_values[7],
                            node_values[8],
                            node_values[9],
                            now,
                            node_values[10],
                        ),
                    )

            safety = safe_state.get("last_safety_decision")
            latency = safe_state.get("latency_ms")

            if safety is not None or latency is not None:
                existing_audit = connection.execute(
                    """
                    SELECT 1
                    FROM audit_log
                    WHERE checkpoint_id = ?
                      AND event_type = 'checkpoint.saved'
                    LIMIT 1
                    """,
                    (checkpoint_id,),
                ).fetchone()

                if not existing_audit:
                    connection.execute(
                        """
                        INSERT INTO audit_log (
                            checkpoint_id,
                            task_id,
                            safety_decision,
                            latency_ms,
                            created_at,
                            event_type,
                            details_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            checkpoint_id,
                            task_id,
                            _json(safety) if safety is not None else None,
                            latency,
                            now,
                            "checkpoint.saved",
                            None,
                        ),
                    )

    return checkpoint_id


def load_checkpoint(checkpoint_id, path=None):
    path = init_db(path)

    with closing(_connect(path)) as connection:
        row = connection.execute(
            """
            SELECT agent_state_json
            FROM checkpoints
            WHERE checkpoint_id = ?
            """,
            (checkpoint_id,),
        ).fetchone()

    if row is None:
        raise KeyError(f"checkpoint not found: {checkpoint_id}")

    return json.loads(row[0])


def get_last_checkpoint(session_id, path=None):
    path = init_db(path)

    with closing(_connect(path)) as connection:
        row = connection.execute(
            """
            SELECT checkpoint_id
            FROM checkpoints
            WHERE session_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()

    return load_checkpoint(row[0], path) if row else None


def list_checkpoints(session_id, path=None):
    path = init_db(path)

    with closing(_connect(path)) as connection:
        rows = connection.execute(
            """
            SELECT checkpoint_id
            FROM checkpoints
            WHERE session_id = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (session_id,),
        ).fetchall()

    return [row[0] for row in rows]


def stats(path=None):
    path = init_db(path)

    with closing(_connect(path)) as connection:
        return {
            "checkpoints": connection.execute(
                "SELECT COUNT(*) FROM checkpoints"
            ).fetchone()[0],
            "nodes": connection.execute(
                "SELECT COUNT(*) FROM nodes"
            ).fetchone()[0],
            "actions": connection.execute(
                "SELECT COUNT(*) FROM actions"
            ).fetchone()[0],
            "audit_log": connection.execute(
                "SELECT COUNT(*) FROM audit_log"
            ).fetchone()[0],
        }
