"""Task, plan and node lifecycle persistence.

Stores operational metadata only. Raw user goals, prompts, typed text,
screen text and executor output are deliberately excluded.
"""

import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from persistence.action_store import database_path, persistence_enabled
from persistence.migrate import migrate_database


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _execution_mode():
    live = os.getenv("NELLY_LIVE_INPUT", "").lower() in (
        "1", "true", "yes", "on"
    )
    return "live" if live else "dry_run"


def _connect():
    con = sqlite3.connect(database_path(), timeout=10)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _fingerprint(goal):
    normalized = " ".join((goal or "").lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def start_task(init, goal):
    """Create the task row before the graph starts."""

    if not persistence_enabled():
        return False

    migrate_database(database_path())
    now = _now()

    with closing(_connect()) as con, con:
        con.execute(
            """
            INSERT INTO tasks (
                task_id, session_id, source, status, execution_mode,
                request_fingerprint, created_at, started_at, updated_at
            )
            VALUES (?, ?, ?, 'planning', ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                session_id = excluded.session_id,
                source = excluded.source,
                execution_mode = excluded.execution_mode,
                request_fingerprint = excluded.request_fingerprint,
                status = 'planning',
                started_at = excluded.started_at,
                updated_at = excluded.updated_at
            """,
            (
                init["task_id"],
                init.get("session_id"),
                init.get("task_source", "text"),
                _execution_mode(),
                _fingerprint(goal),
                now,
                now,
                now,
            ),
        )

    return True


def _safe_node_status(status):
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
        raise ValueError(f"Unsupported node status: {status!r}")

    return status



def _node_round(node, fallback):
    history = node.get("history") or []

    if node.get("status") == "superseded" and history:
        # A superseded node belongs to the plan round before the replan.
        try:
            return max(1, int(history[-1].get("round", fallback)))
        except (TypeError, ValueError):
            pass

    return fallback


def _plan_status(round_number, final_round, task_status):
    if round_number < final_round:
        return "superseded"

    if task_status in ("completed", "dry_run"):
        return "completed"

    if task_status in ("cancelled", "denied"):
        return task_status

    if task_status == "failed":
        return "failed"

    return "incomplete"


def persist_plan_snapshot(con, task_id, state, task_status, now):
    """Persist plan rounds and safe node metadata in the caller's transaction."""

    final_round = max(1, int(state.get("plan_round", 1) or 1))
    plan_ids = {}

    for round_number in range(1, final_round + 1):
        plan_id = f"{task_id}:round:{round_number}"
        plan_ids[round_number] = plan_id

        status = _plan_status(
            round_number, final_round, task_status
        )

        con.execute(
            """
            INSERT INTO plans (
                plan_id, task_id, round, status, created_at, completed_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(plan_id) DO UPDATE SET
                status = excluded.status,
                completed_at = excluded.completed_at
            """,
            (
                plan_id,
                task_id,
                round_number,
                status,
                now,
                now,
            ),
        )

    current_nodes = state.get("nodes") or []
    superseded_nodes = state.get("superseded_nodes") or []

    # Only operational metadata is persisted. Do not store node descriptions,
    # flags, planner reasoning or other task-specific text.
    candidates = []

    for index, node in enumerate(current_nodes):
        candidates.append((node, final_round, index))

    for index, node in enumerate(superseded_nodes):
        round_number = _node_round(node, final_round)
        candidates.append((node, round_number, index))

    verifications = state.get("verifications") or []

    for node, round_number, index in candidates:
        node_id = str(node.get("id") or f"node-{index + 1}")
        status = _safe_node_status(node.get("status", "pending"))
        app = node.get("app")
        source = node.get("backend") or node.get("worker")

        checks = [
            v for v in verifications
            if v.get("node") == node.get("node") and int(v.get("round", round_number) or round_number) == round_number
        ]
        latest = checks[-1] if checks else {}

        passed = latest.get("passed")
        verify_passed = (
            int(bool(passed)) if passed is not None else None
        )

        con.execute(
            """
            INSERT INTO nodes (
                plan_id, task_id, node_id, round, node_name,
                app, status, source, verify_passed, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(plan_id, node_id) DO UPDATE SET
                app = excluded.app,
                status = excluded.status,
                source = excluded.source,
                verify_passed = excluded.verify_passed,
                updated_at = excluded.updated_at
            """,
            (
                plan_ids[round_number],
                task_id,
                node_id,
                round_number,
                f"Node {node_id}",
                app,
                status,
                source,
                verify_passed,
                now,
                now,
            ),
        )


def finish_task(init, final):
    """Persist final task status and its plan/node snapshot atomically."""

    if not persistence_enabled():
        return False

    migrate_database(database_path())

    task_id = init["task_id"]
    status = str(final.get("status") or "incomplete").lower()
    now = _now()

    with closing(_connect()) as con, con:
        con.execute(
            """
            INSERT OR IGNORE INTO tasks (
                task_id, session_id, source, status, execution_mode,
                created_at, updated_at
            )
            VALUES (?, ?, ?, 'planning', ?, ?, ?)
            """,
            (
                task_id,
                init.get("session_id"),
                init.get("task_source", "text"),
                _execution_mode(),
                now,
                now,
            ),
        )

        persist_plan_snapshot(
            con, task_id, final, status, now
        )

        con.execute(
            """
            UPDATE tasks
            SET status = ?,
                completed_at = ?,
                updated_at = ?
            WHERE task_id = ?
            """,
            (status, now, now, task_id),
        )

    return True
