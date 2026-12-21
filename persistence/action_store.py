
"""Strict persistence for action intents, safety decisions and outcomes.

Only operational metadata is stored. Request parameters, typed text, URLs,
page content and executor output are deliberately excluded.
"""

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class ActionPersistenceError(RuntimeError):
    """An action could not be safely recorded before execution."""


class DuplicateActionIntentError(ActionPersistenceError):
    """An action ID has already been recorded; it must not execute again."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def persistence_enabled():
    if os.getenv("NELLY_PERSIST", "1").lower() in ("0", "false", "off"):
        return False

    return os.getenv("NELLY_DB", "").lower() != "off"


def database_path():
    configured = os.getenv("NELLY_DB")

    if configured:
        return configured

    if os.name == "nt":
        root = os.getenv("LOCALAPPDATA") or str(
            Path.home() / "AppData" / "Local"
        )
        return str(Path(root) / "NELLY" / "agent.db")

    return str(
        Path.home() / ".local" / "share" / "nelly" / "agent.db"
    )


def _connect():
    path = database_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(path, timeout=10)
    con.execute("PRAGMA foreign_keys = ON")

    return con


def _ensure_database():
    from persistence.migrate import migrate_database

    migrate_database(database_path())


def _execution_mode(request):
    """Read and validate the execution mode fixed by the request."""
    if not isinstance(request, dict):
        raise ActionPersistenceError(
            "Execution mode requires an execution request"
        )

    mode = request.get("execution_mode")

    if mode not in ("live", "dry_run"):
        raise ActionPersistenceError(
            f"Invalid or missing execution_mode: {mode!r}"
        )

    return mode


def _safe_text(value, limit=300):
    """Keep short metadata while removing common sensitive content."""

    if not isinstance(value, str):
        return None

    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    value = re.sub(r"https?://\S+", "[redacted-url]", value)
    value = re.sub(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "[redacted-email]",
        value,
    )
    value = re.sub(r"""(['"]).*?\1""", "[redacted]", value)

    return value.strip()[:limit] or None


def _safe_metadata(value, limit=200):
    """Accept only short string metadata values."""

    if not isinstance(value, str):
        return None

    return _safe_text(value, limit)


def _ensure_action_context(con, request, task_id, now, executor):
    """Ensure the task, plan and node exist before inserting an action."""

    mode = _execution_mode(request)

    con.execute(
        """
        INSERT OR IGNORE INTO tasks (
            task_id, status, execution_mode, is_test,
            created_at, updated_at
        )
        VALUES (?, 'running', ?, 0, ?, ?)
        """,
        (task_id, mode, now, now),
    )

    plan_id = request.get("plan_id")
    node_id = request.get("node_id")
    round_number = request.get("round")

    if not plan_id and round_number is None:
        return

    if not plan_id or not node_id or round_number is None:
        raise ActionPersistenceError(
            "Planning metadata requires plan_id, node_id and round"
        )

    try:
        round_number = int(round_number)
    except (TypeError, ValueError) as exc:
        raise ActionPersistenceError(
            "Planning round must be a positive integer"
        ) from exc

    if round_number < 1:
        raise ActionPersistenceError(
            "Planning round must be a positive integer"
        )

    plan_id = str(plan_id)
    node_id = str(node_id)

    if not plan_id.strip() or not node_id.strip():
        raise ActionPersistenceError(
            "plan_id and node_id cannot be empty"
        )

    expected_plan_id = f"{task_id}:round:{round_number}"

    if plan_id != expected_plan_id:
        raise ActionPersistenceError(
            "Plan ID does not match the task ID and planning round"
        )

    con.execute(
        """
        INSERT OR IGNORE INTO plans (
            plan_id, task_id, round, status, created_at
        )
        VALUES (?, ?, ?, 'running', ?)
        """,
        (plan_id, task_id, round_number, now),
    )

    existing_plan = con.execute(
        """
        SELECT task_id, round
        FROM plans
        WHERE plan_id = ?
        """,
        (plan_id,),
    ).fetchone()

    if existing_plan is None:
        raise ActionPersistenceError(
            f"Could not create plan {plan_id}"
        )

    if existing_plan[0] != task_id or existing_plan[1] != round_number:
        raise ActionPersistenceError(
            f"Plan {plan_id} belongs to a different task or round"
        )

    con.execute(
        """
        INSERT OR IGNORE INTO nodes (
            plan_id, task_id, node_id, round,
            node_name, app, source, status,
            created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (
            plan_id,
            task_id,
            node_id,
            round_number,
            f"Node {node_id}",
            request.get("application"),
            executor,
            now,
            now,
        ),
    )

    existing_node = con.execute(
        """
        SELECT task_id, round
        FROM nodes
        WHERE plan_id = ? AND node_id = ?
        """,
        (plan_id, node_id),
    ).fetchone()

    if existing_node is None:
        raise ActionPersistenceError(
            f"Could not create node {node_id} in plan {plan_id}"
        )

    if existing_node[0] != task_id or existing_node[1] != round_number:
        raise ActionPersistenceError(
            f"Node {node_id} belongs to an inconsistent task or round"
        )


def record_safety_decision(request, verdict):
    """Persist a safety verdict before any executor dispatch."""

    if not persistence_enabled():
        return False
    if not isinstance(request, dict):
       raise ActionPersistenceError(
            "Safety decision requires an action request dictionary"
        )
    if not isinstance(verdict, dict):
        raise ActionPersistenceError(
            "Safety verdict must be a dictionary"
        )

    action_id = request.get("action_id")
    task_id = request.get("task_id")
    action_type = str(request.get("action_type") or "").lower()
    decision = str(verdict.get("decision") or "").strip().lower()

    allowed = {
        "approved",
        "rejected",
        "blocked",
        "needs_user_approval",
    }

    if not action_id or not task_id or not action_type:
        raise ActionPersistenceError(
            "Safety decision requires action_id, task_id and action_type"
        )

    if decision not in allowed:
        raise ActionPersistenceError(
            f"Unsupported safety decision: {decision!r}"
        )

    if verdict.get("action_id") not in (None, action_id):
        raise ActionPersistenceError("Safety verdict action_id mismatch")

    if verdict.get("task_id") not in (None, task_id):
        raise ActionPersistenceError("Safety verdict task_id mismatch")

    approval_scope = verdict.get("approval_scope")

    if approval_scope not in (None, "once", "session", "task", "always"):
        raise ActionPersistenceError(
            f"Unsupported approval scope: {approval_scope!r}"
        )

    _ensure_database()
    now = _now()
    mode = _execution_mode(request)

    reason = None

    result_status = {
        "approved": "pending",
        "rejected": "blocked",
        "blocked": "blocked",
        "needs_user_approval": "awaiting_confirmation",
    }[decision]

    metadata = {
        "policy_id": _safe_metadata(verdict.get("policy_id")),
        "policy_mode": _safe_metadata(verdict.get("policy_mode")),
        "approval_id": _safe_metadata(verdict.get("approval_id")),
        "approval_scope": approval_scope,
        "proposal_hash": _safe_metadata(verdict.get("proposal_hash")),
        "reject_code": _safe_metadata(verdict.get("reject_code")),
    }

    try:
        with closing(_connect()) as con, con:

            _ensure_action_context(
                con,
                request,
                task_id,
                now,
                "safety",
            )

            existing = con.execute(
                """
                SELECT decision, result_status, started_at,
                       completed_at, task_id, action_type
                FROM actions
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()

            if existing:
                old_decision, old_status, started_at, completed_at, old_task, old_type = existing

                if old_task != task_id or old_type != action_type:
                    raise ActionPersistenceError(
                        f"Action {action_id} has conflicting identity metadata"
                    )

                if started_at is not None or completed_at is not None:
                    raise ActionPersistenceError(
                        f"Action {action_id} has already entered execution"
                    )

                if old_decision in ("rejected", "blocked") and decision != old_decision:
                    raise ActionPersistenceError(
                        f"Action {action_id} already has a final safety decision"
                    )

                if old_status not in (
                    "pending",
                    "awaiting_confirmation",
                    "blocked",
                ):
                    raise ActionPersistenceError(
                        f"Action {action_id} already has a final result"
                    )

                con.execute(
                    """
                    UPDATE actions
                    SET decision = ?,
                        policy_id = ?,
                        policy_mode = ?,
                        approval_id = ?,
                        approval_scope = ?,
                        proposal_hash = ?,
                        reason = ?,
                        reject_code = ?,
                        result_status = ?
                    WHERE action_id = ?
                    """,
                    (
                        decision,
                        metadata["policy_id"],
                        metadata["policy_mode"],
                        metadata["approval_id"],
                        metadata["approval_scope"],
                        metadata["proposal_hash"],
                        reason,
                        metadata["reject_code"],
                        result_status,
                        action_id,
                    ),
                )

            else:
                con.execute(
                    """
                    INSERT INTO actions (
                        action_id, task_id, plan_id, node_id,
                        action_type, element_id, risk_level,
                        decision, policy_id, policy_mode,
                        approval_id, approval_scope, proposal_hash,
                        reason, reject_code, result_status,
                        execution_mode, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        action_id,
                        task_id,
                        request.get("plan_id"),
                        request.get("node_id"),
                        action_type,
                        request.get("target_element_id"),
                        _safe_metadata(verdict.get("risk_level"))
                        or _safe_metadata(request.get("risk_level")),
                        decision,
                        metadata["policy_id"],
                        metadata["policy_mode"],
                        metadata["approval_id"],
                        metadata["approval_scope"],
                        metadata["proposal_hash"],
                        reason,
                        metadata["reject_code"],
                        result_status,
                        mode,
                        now,
                    ),
                )

            con.execute(
                """
                INSERT INTO audit_log (
                    task_id, action_id, safety_decision,
                    event_type, details_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    action_id,
                    decision,
                    "safety_decision",
                    json.dumps(metadata),
                    now,
                ),
            )

        return True

    except ActionPersistenceError:
        raise

    except Exception as exc:
        raise ActionPersistenceError(
            f"Could not persist safety decision: "
            f"{type(exc).__name__}: {exc}"
        ) from exc


def record_action_intent(request, executor):
    """Persist execution intent before dispatch."""

    if not persistence_enabled():
        return False

    action_id = request.get("action_id")
    task_id = request.get("task_id")
    action_type = str(request.get("action_type") or "").lower()

    if not action_id or not task_id or not action_type:
        raise ActionPersistenceError(
            "Action intent requires action_id, task_id and action_type"
        )

    _ensure_database()
    now = _now()
    mode = _execution_mode(request)

    try:
        with closing(_connect()) as con, con:

            _ensure_action_context(
                con,
                request,
                task_id,
                now,
                executor,
            )

            existing = con.execute(
                """
                SELECT decision, result_status, started_at,
                       completed_at, task_id, action_type
                FROM actions
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()

            if existing:
                decision, status, started_at, completed_at, old_task, old_type = existing

                if old_task != task_id or old_type != action_type:
                    raise ActionPersistenceError(
                        f"Action {action_id} has conflicting identity metadata"
                    )

                if decision != "approved":
                    raise ActionPersistenceError(
                        f"Action {action_id} cannot execute: "
                        f"safety decision is {decision}"
                    )

                if started_at is not None or completed_at is not None:
                    raise DuplicateActionIntentError(
                        f"Action {action_id} was already dispatched"
                    )

                if status != "pending":
                    raise ActionPersistenceError(
                        f"Action {action_id} cannot execute "
                        f"with result status {status}"
                    )

                con.execute(
                    """
                    UPDATE actions
                    SET executor = ?,
                        execution_mode = ?,
                        started_at = ?
                    WHERE action_id = ?
                    """,
                    (executor, mode, now, action_id),
                )

            else:
                raise ActionPersistenceError(
                    f"Action {action_id} has no persisted safety decision"
                )

        return True

    except ActionPersistenceError:
        raise

    except sqlite3.IntegrityError as exc:
        raise DuplicateActionIntentError(
            f"Action {action_id} could not be recorded: {exc}"
        ) from exc

    except Exception as exc:
        raise ActionPersistenceError(
            f"Could not persist action intent: "
            f"{type(exc).__name__}: {exc}"
        ) from exc



def record_action_outcome(request, executor, result=None, unknown=False):
    """Record a safe outcome summary without storing raw executor output."""

    if not persistence_enabled():
        return False

    action_id = request.get("action_id")

    if not action_id:
        raise ActionPersistenceError(
            "Action outcome requires an action_id"
        )

    result = result if isinstance(result, dict) else {}

    output = result.get("output")
    output = output if isinstance(output, dict) else {}

    latency = result.get("duration_ms")

    if not isinstance(latency, (int, float)):
        latency = None

    _ensure_database()

    try:
        with closing(_connect()) as con, con:

            existing = con.execute(
                """
                SELECT execution_mode
                FROM actions
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()

            if existing is None:
                raise ActionPersistenceError(
                    f"No persisted intent exists for action {action_id}"
                )

            execution_mode = existing[0]
            raw_status = result.get("status")

            # Preserve actual failures and cancellations in dry-run mode.
            is_dry_run = (
                execution_mode == "dry_run"
                or output.get("dry_run")
                or raw_status == "dry_run"
            )

            if is_dry_run:
                if raw_status in ("failed", "blocked", "cancelled"):
                    status = raw_status
                else:
                    status = "dry_run"

            elif unknown or output.get("may_have_acted"):
                status = "unknown"

            else:
                status = {
                    "success": "success",
                    "failed": "failed",
                    "partial": "partial",
                    "blocked": "blocked",
                    "cancelled": "cancelled",
                    "awaiting_confirmation": "awaiting_confirmation",
                    "unknown": "unknown",
                }.get(raw_status, "unknown")

            con.execute(
                """
                UPDATE actions
                SET result_status = ?,
                    executor = ?,
                    latency_ms = ?,
                    completed_at = ?
                WHERE action_id = ?
                """,
                (
                    status,
                    executor,
                    int(latency) if latency is not None else None,
                    _now(),
                    action_id,
                ),
            )

        return True

    except ActionPersistenceError:
        raise

    except Exception as exc:
        raise ActionPersistenceError(
            f"Could not persist action outcome: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
