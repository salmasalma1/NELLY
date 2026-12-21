
"""Safe, transactional migration to NELLY application database schema v3."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


SCHEMA_PATH = Path(__file__).with_name("schema.sql")

NODE_STATUSES = {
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


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {
        row["name"]
        for row in conn.execute(f'PRAGMA table_info("{table}")')
    }


def _execute_schema(conn: sqlite3.Connection) -> None:
    """Execute schema.sql statement-by-statement inside the current transaction."""
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_PATH}")

    pending = ""

    with SCHEMA_PATH.open("r", encoding="utf-8") as file:
        for line in file:
            pending += line

            if sqlite3.complete_statement(pending):
                statement = pending.strip()
                if statement:
                    conn.execute(statement)
                pending = ""

    if pending.strip():
        raise RuntimeError("The end of schema.sql contains an incomplete SQL statement.")


def _copy_legacy_steps(conn: sqlite3.Connection) -> int:
    if not _table_exists(conn, "steps_legacy"):
        return 0

    old_columns = _columns(conn, "steps_legacy")
    required = {"id", "checkpoint_id", "step_id"}
    missing = required - old_columns

    if missing:
        raise RuntimeError(
            "Cannot migrate legacy steps; missing columns: "
            + ", ".join(sorted(missing))
        )

    rows = conn.execute("SELECT * FROM steps_legacy ORDER BY id").fetchall()

    for row in rows:
        old = dict(row)
        old_status = old.get("status")
        node_status = (
            old_status if old_status in NODE_STATUSES else "pending"
        )

        checkpoint_id = old.get("checkpoint_id")

        if checkpoint_id is not None:
            exists = conn.execute(
                "SELECT 1 FROM checkpoints WHERE checkpoint_id = ?",
                (checkpoint_id,),
            ).fetchone()

            if exists is None:
                raise RuntimeError(
                    f"Legacy step {old['id']} references missing checkpoint "
                    f"{checkpoint_id!r}. Migration stopped to avoid losing the relationship."
                )

        created_at = None

        if checkpoint_id is not None:
            checkpoint = conn.execute(
                "SELECT created_at FROM checkpoints WHERE checkpoint_id = ?",
                (checkpoint_id,),
            ).fetchone()

            if checkpoint:
                created_at = checkpoint["created_at"]

        created_at = created_at or "legacy-record"
        updated_at = created_at

        conn.execute(
            """
            INSERT INTO nodes (
                checkpoint_id,
                legacy_row_id,
                legacy_step_id,
                node_id,
                node_name,
                description,
                app,
                status,
                legacy_status,
                bbox_norm,
                confidence,
                source,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                checkpoint_id,
                old["id"],
                old["step_id"],
                f"legacy-step-{old['id']}",
                None,
                old.get("description"),
                old.get("app"),
                node_status,
                old_status,
                old.get("bbox_norm"),
                old.get("confidence"),
                old.get("source"),
                created_at,
                updated_at,
            ),
        )

    return len(rows)


def _copy_legacy_audit(conn: sqlite3.Connection) -> int:
    if not _table_exists(conn, "audit_log_legacy"):
        return 0

    old_columns = _columns(conn, "audit_log_legacy")
    rows = conn.execute("SELECT * FROM audit_log_legacy ORDER BY id").fetchall()

    for row in rows:
        old = dict(row)

        checkpoint_id = old.get("checkpoint_id")

        if checkpoint_id is not None:
            exists = conn.execute(
                "SELECT 1 FROM checkpoints WHERE checkpoint_id = ?",
                (checkpoint_id,),
            ).fetchone()

            if exists is None:
                raise RuntimeError(
                    f"Legacy audit entry references missing checkpoint "
                    f"{checkpoint_id!r}. Migration stopped to preserve integrity."
                )

        values = {
            "checkpoint_id": old.get("checkpoint_id"),
            "safety_decision": old.get("safety_decision"),
            "latency_ms": old.get("latency_ms"),
            "created_at": old.get("created_at"),
            "task_id": old.get("task_id"),
            "action_id": old.get("action_id"),
            "event_type": old.get("event_type"),
            "details_json": old.get("details_json"),
        }

        if "id" in old_columns:
            conn.execute(
                """
                INSERT INTO audit_log (
                    id, checkpoint_id, safety_decision, latency_ms,
                    created_at, task_id, action_id, event_type, details_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    old["id"],
                    values["checkpoint_id"],
                    values["safety_decision"],
                    values["latency_ms"],
                    values["created_at"],
                    values["task_id"],
                    values["action_id"],
                    values["event_type"],
                    values["details_json"],
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO audit_log (
                    checkpoint_id, safety_decision, latency_ms,
                    created_at, task_id, action_id, event_type, details_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(values.values()),
            )

    return len(rows)


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    """Upgrade v2 actions table to support task-level approval scope."""

    if not _table_exists(conn, "actions"):
        raise RuntimeError(
            "Schema version 2 exists, but the actions table is missing."
        )

    action_columns = _columns(conn, "actions")

    required_columns = {
        "action_id",
        "checkpoint_id",
        "task_id",
        "plan_id",
        "node_id",
        "action_type",
        "element_id",
        "risk_level",
        "decision",
        "policy_id",
        "policy_mode",
        "approval_id",
        "approval_scope",
        "proposal_hash",
        "reason",
        "reject_code",
        "result_status",
        "executor",
        "execution_mode",
        "evidence_json",
        "screenshot_ref",
        "latency_ms",
        "created_at",
        "started_at",
        "completed_at",
    }

    missing = required_columns - action_columns
    if missing:
        raise RuntimeError(
            "Cannot migrate v2 actions table. Missing columns: "
            + ", ".join(sorted(missing))
        )

    conn.execute("""
        CREATE TABLE actions_v3 (
            action_id       TEXT PRIMARY KEY,
            checkpoint_id   TEXT,
            task_id          TEXT NOT NULL,
            plan_id          TEXT,
            node_id          TEXT,
            action_type      TEXT NOT NULL,
            element_id       TEXT,
            risk_level       TEXT,
            decision         TEXT NOT NULL DEFAULT 'not_required'
                             CHECK (decision IN (
                                 'approved', 'rejected',
                                 'needs_user_approval', 'blocked',
                                 'not_required'
                             )),
            policy_id        TEXT,
            policy_mode      TEXT,
            approval_id      TEXT,
            approval_scope   TEXT
                             CHECK (
                                 approval_scope IS NULL OR
                                 approval_scope IN (
                                     'once', 'session', 'task', 'always'
                                 )
                             ),
            proposal_hash    TEXT,
            reason           TEXT,
            reject_code      TEXT,
            result_status    TEXT NOT NULL DEFAULT 'pending'
                             CHECK (result_status IN (
                                 'pending', 'success', 'failed', 'partial',
                                 'blocked', 'cancelled',
                                 'awaiting_confirmation',
                                 'unknown', 'dry_run'
                             )),
            executor         TEXT,
            execution_mode   TEXT,
            evidence_json    TEXT,
            screenshot_ref   TEXT,
            latency_ms       INTEGER,
            created_at       TEXT NOT NULL,
            started_at       TEXT,
            completed_at     TEXT,
            FOREIGN KEY (checkpoint_id)
                REFERENCES checkpoints(checkpoint_id),
            FOREIGN KEY (task_id)
                REFERENCES tasks(task_id),
            FOREIGN KEY (plan_id)
                REFERENCES plans(plan_id)
        )
    """)

    columns = [
        "action_id",
        "checkpoint_id",
        "task_id",
        "plan_id",
        "node_id",
        "action_type",
        "element_id",
        "risk_level",
        "decision",
        "policy_id",
        "policy_mode",
        "approval_id",
        "approval_scope",
        "proposal_hash",
        "reason",
        "reject_code",
        "result_status",
        "executor",
        "execution_mode",
        "evidence_json",
        "screenshot_ref",
        "latency_ms",
        "created_at",
        "started_at",
        "completed_at",
    ]

    column_sql = ", ".join(columns)

    conn.execute(
        f"""
        INSERT INTO actions_v3 ({column_sql})
        SELECT {column_sql}
        FROM actions
        """
    )

    conn.execute("DROP TABLE actions")
    conn.execute("ALTER TABLE actions_v3 RENAME TO actions")

    # Recreate indexes and record schema version 3.
    _execute_schema(conn)







def migrate_database(database_path: str | Path) -> dict:
    """Create a fresh v3 database or safely migrate an existing database."""
    database_path = Path(database_path).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(database_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        existing_tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

        if "schema_version" in existing_tables:
            versions = {
                row["version"]
                for row in conn.execute(
                    "SELECT version FROM schema_version"
                )
            }

            # Version 3 is the current schema.
            if 3 in versions:
                return {
                    "status": "already_current",
                    "database": str(database_path),
                    "steps_migrated": 0,
                    "audit_entries_migrated": 0,
                }

            # Upgrade an existing v2 database to v3.
            if 2 in versions:
                conn.execute("BEGIN IMMEDIATE")

                try:
                    _migrate_v2_to_v3(conn)

                    violations = conn.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchall()

                    if violations:
                        raise RuntimeError(
                            "Foreign-key validation failed during v2 to v3 "
                            f"migration: {[tuple(row) for row in violations]}"
                        )

                    conn.commit()

                    return {
                        "status": "migrated",
                        "database": str(database_path),
                        "steps_migrated": 0,
                        "audit_entries_migrated": 0,
                    }

                except Exception:
                    conn.rollback()
                    raise

        if "steps" in existing_tables and "nodes" in existing_tables:
            raise RuntimeError(
                "Both steps and nodes tables already exist. "
                "Manual inspection is required; no changes were made."
            )

        if "steps_legacy" in existing_tables:
            raise RuntimeError(
                "A steps_legacy table already exists. "
                "Manual inspection is required; no changes were made."
            )

        if (
            "audit_log" in existing_tables
            and "audit_log_legacy" in existing_tables
        ):
            raise RuntimeError(
                "Both audit_log and audit_log_legacy already exist. "
                "Manual inspection is required; no changes were made."
            )

        conn.execute("BEGIN IMMEDIATE")

        # Keep the old tables temporarily while the new schema is created.
        if "steps" in existing_tables:
            conn.execute("ALTER TABLE steps RENAME TO steps_legacy")

        if "audit_log" in existing_tables:
            conn.execute(
                "ALTER TABLE audit_log RENAME TO audit_log_legacy"
            )

        # Existing checkpoint structure is part of the public API.
        if "checkpoints" in existing_tables:
            checkpoint_columns = _columns(conn, "checkpoints")
            required_checkpoint_columns = {
                "checkpoint_id",
                "session_id",
                "task_id",
                "step_number",
                "agent_state_json",
                "created_at",
            }

            missing = required_checkpoint_columns - checkpoint_columns
            if missing:
                raise RuntimeError(
                    "Existing checkpoints table is missing columns: "
                    + ", ".join(sorted(missing))
                )

        _execute_schema(conn)

        steps_count = _copy_legacy_steps(conn)
        audit_count = _copy_legacy_audit(conn)

        # Drop temporary legacy tables only after successful copying.
        if _table_exists(conn, "steps_legacy"):
            conn.execute("DROP TABLE steps_legacy")

        if _table_exists(conn, "audit_log_legacy"):
            conn.execute("DROP TABLE audit_log_legacy")

        violations = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if violations:
            raise RuntimeError(
                "Foreign-key validation failed: "
                f"{[tuple(row) for row in violations]}"
            )

        conn.commit()

        return {
            "status": "migrated",
            "database": str(database_path),
            "steps_migrated": steps_count,
            "audit_entries_migrated": audit_count,
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()



def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migrate the NELLY application database to schema v3."
    )
    parser.add_argument(
        "database",
        help="Path to the SQLite application database to migrate.",
    )
    args = parser.parse_args()

    result = migrate_database(args.database)

    print("Migration result:")
    for key, value in result.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
