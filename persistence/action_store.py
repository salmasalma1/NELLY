
"""Strict persistence for action intents and outcomes.

Only operational metadata is stored. Request parameters, typed text, URLs,
page content and executor output are deliberately excluded.
"""

import os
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


def _execution_mode():
    live = os.getenv("NELLY_LIVE_INPUT", "").lower() in (
        "1", "true", "yes", "on"
    )

    return "live" if live else "dry_run"


def _ensure_action_context(con, request, task_id, now, executor):
    """Ensure the task, plan and node exist before inserting an action."""

    mode = _execution_mode()

    # The task is the root parent record.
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

    # Preserve compatibility with older callers that do not provide
    # planning metadata. A legacy node_id alone is not a plan reference.
    if not plan_id and round_number is None:
        return

    # Once plan metadata is supplied, require the complete set.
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

    # Create the plan if lifecycle persistence has not created it yet.
    con.execute(
        """
        INSERT OR IGNORE INTO plans (
            plan_id, task_id, round, status, created_at
        )
        VALUES (?, ?, ?, 'running', ?)
        """,
        (plan_id, task_id, round_number, now),
    )

    # Confirm that an existing plan belongs to this task and round.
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

    # Create the operational node record if it does not exist.
    # Lifecycle persistence can later update its status and verification.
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


def record_action_intent(request, executor):
    """Persist intent before dispatch. Raises if persistence is unavailable."""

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
    mode = _execution_mode()

    try:
        with closing(_connect()) as con, con:

            _ensure_action_context(
                con,
                request,
                task_id,
                now,
                executor,
            )

            try:
                con.execute(
                    """
                    INSERT INTO actions (
                        action_id, task_id, plan_id, node_id,
                        action_type, element_id, risk_level,
                        decision, result_status, executor,
                        execution_mode, created_at, started_at
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        'approved', 'pending', ?, ?, ?, ?
                    )
                    """,
                    (
                        action_id,
                        task_id,
                        request.get("plan_id"),
                        request.get("node_id"),
                        action_type,
                        request.get("target_element_id"),
                        request.get("risk_level"),
                        executor,
                        mode,
                        now,
                        now,
                    ),
                )

            except sqlite3.IntegrityError as exc:
                existing = con.execute(
                    "SELECT 1 FROM actions WHERE action_id = ?",
                    (action_id,),
                ).fetchone()

                if existing:
                    raise DuplicateActionIntentError(
                        f"Action {action_id} was already recorded; "
                        "refusing to execute it again"
                    ) from exc

                raise

        return True

    except ActionPersistenceError:
        raise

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

            # A dry-run intent must never become a real success.
            if (
                execution_mode == "dry_run"
                or output.get("dry_run")
                or result.get("status") == "dry_run"
            ):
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
                }.get(result.get("status"), "unknown")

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
