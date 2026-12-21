
import re
import sqlite3
import tempfile
import unittest
import sys
from pathlib import Path

# Add the project root so the test can import persistence.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from persistence.migrate import migrate_database


class PersistenceMigrationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "legacy_test.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_legacy_database(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")

        conn.executescript("""
            CREATE TABLE checkpoints (
                checkpoint_id TEXT PRIMARY KEY,
                session_id TEXT,
                task_id TEXT,
                step_number INTEGER,
                agent_state_json TEXT,
                created_at TEXT
            );

            CREATE TABLE steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                checkpoint_id TEXT,
                step_id INTEGER,
                description TEXT,
                app TEXT,
                status TEXT,
                bbox_norm TEXT,
                confidence REAL,
                source TEXT,
                FOREIGN KEY (checkpoint_id)
                    REFERENCES checkpoints(checkpoint_id)
            );

            CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                checkpoint_id TEXT,
                safety_decision TEXT,
                latency_ms INTEGER,
                created_at TEXT,
                FOREIGN KEY (checkpoint_id)
                    REFERENCES checkpoints(checkpoint_id)
            );

            INSERT INTO checkpoints VALUES (
                'checkpoint-001',
                'session-001',
                'task-001',
                2,
                '{"test": true}',
                '2026-12-01T10:00:00'
            );

            INSERT INTO steps (
                checkpoint_id, step_id, description, app,
                status, bbox_norm, confidence, source
            ) VALUES
            (
                'checkpoint-001', 1, 'Open browser',
                'Chrome', 'succeeded', '[0.1,0.2,0.3,0.4]',
                0.95, 'vision'
            ),
            (
                'checkpoint-001', 2, 'Click search',
                'Chrome', 'pending', '[0.2,0.3,0.4,0.5]',
                0.88, 'vision'
            );

            INSERT INTO audit_log (
                checkpoint_id, safety_decision, latency_ms, created_at
            ) VALUES (
                'checkpoint-001', 'approved', 120,
                '2026-12-01T10:01:00'
            );
        """)

        conn.commit()
        conn.close()

    def create_v2_database(self):
        schema_path = PROJECT_ROOT / "persistence" / "schema.sql"
        schema = schema_path.read_text(encoding="utf-8")

        # Recreate the v2 approval_scope constraint.
        schema, constraint_count = re.subn(
            r"approval_scope\s+TEXT\s+CHECK\s*\(\s*"
            r"approval_scope\s+IS\s+NULL\s+OR\s+"
            r"approval_scope\s+IN\s*\(\s*"
            r"'once'\s*,\s*'session'\s*,\s*'task'\s*,\s*'always'"
            r"\s*\)\s*\)",
            "approval_scope TEXT CHECK "
            "(approval_scope IS NULL OR "
            "approval_scope IN ('once','session','always'))",
            schema,
            count=1,
        )

        self.assertEqual(
            constraint_count,
            1,
            "Could not find the v3 approval_scope constraint in schema.sql"
        )

        # Mark this database as schema version 2.
        schema, version_count = re.subn(
            r"VALUES\s*\(\s*3\s*,\s*datetime\('now'\)\s*,\s*'[^']*'\s*\)",
            "VALUES (2, datetime('now'), 'Initial NELLY persistence schema v2')",
            schema,
            count=1,
        )

        self.assertEqual(
            version_count,
            1,
            "Could not find the v3 schema_version INSERT in schema.sql"
        )

        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema)

        # Insert a task while respecting required columns in the schema.
        task_columns = conn.execute(
            "PRAGMA table_info(tasks)"
        ).fetchall()

        task_values = {}

        for column in task_columns:
            name = column[1]
            data_type = (column[2] or "").upper()
            not_null = column[3]
            default_value = column[4]
            primary_key = column[5]

            if name == "task_id":
                task_values[name] = "task-v2-001"

            elif primary_key or (not_null and default_value is None):
                if "INT" in data_type:
                    task_values[name] = 1
                elif any(
                    data_type_part in data_type
                    for data_type_part in ("REAL", "FLOAT", "DOUBLE")
                ):
                    task_values[name] = 1.0
                else:
                    task_values[name] = "migration-test"

        columns = list(task_values)
        placeholders = ", ".join("?" for _ in columns)
        column_names = ", ".join(f'"{name}"' for name in columns)

        conn.execute(
            f"INSERT INTO tasks ({column_names}) VALUES ({placeholders})",
            [task_values[name] for name in columns],
        )

        # Insert an existing v2 action that the migration must preserve.
        conn.execute(
            """
            INSERT INTO actions (
                action_id,
                task_id,
                action_type,
                decision,
                approval_scope,
                result_status,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "action-v2-001",
                "task-v2-001",
                "click",
                "approved",
                "session",
                "pending",
                "2026-12-20T10:00:00",
            ),
        )
                # Insert an audit record linked to the existing action.
        conn.execute(
            """
            INSERT INTO audit_log (
                task_id,
                action_id,
                event_type,
                details_json,
                created_at
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "task-v2-001",
                "action-v2-001",
                "safety_decision",
                '{"policy_id": "test-policy"}',
                "2026-12-20T10:01:00",
            ),
        )

        conn.commit()
        conn.close()

    def test_legacy_migration_preserves_records(self):
        self.create_legacy_database()

        result = migrate_database(self.db_path)

        self.assertEqual(result["status"], "migrated")
        self.assertEqual(result["steps_migrated"], 2)
        self.assertEqual(result["audit_entries_migrated"], 1)

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row

        # Checkpoint survives unchanged.
        checkpoint = conn.execute(
            "SELECT * FROM checkpoints WHERE checkpoint_id = ?",
            ("checkpoint-001",)
        ).fetchone()

        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["session_id"], "session-001")
        self.assertEqual(checkpoint["task_id"], "task-001")

        # Both old steps now exist as nodes.
        nodes = conn.execute(
            "SELECT * FROM nodes ORDER BY legacy_row_id"
        ).fetchall()

        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0]["description"], "Open browser")
        self.assertEqual(nodes[0]["app"], "Chrome")
        self.assertEqual(nodes[0]["legacy_status"], "succeeded")
        self.assertEqual(nodes[0]["confidence"], 0.95)
        self.assertEqual(nodes[0]["source"], "vision")
        self.assertEqual(nodes[0]["legacy_step_id"], 1)

        self.assertEqual(nodes[1]["description"], "Click search")
        self.assertEqual(nodes[1]["legacy_status"], "pending")

        # Original audit data survives.
        audit = conn.execute(
            "SELECT * FROM audit_log"
        ).fetchone()

        self.assertIsNotNone(audit)
        self.assertEqual(audit["safety_decision"], "approved")
        self.assertEqual(audit["latency_ms"], 120)

        # Old tables are removed after successful migration.
        table_names = {
            row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

        self.assertNotIn("steps", table_names)
        self.assertNotIn("steps_legacy", table_names)
        self.assertNotIn("audit_log_legacy", table_names)

        # Schema version and foreign keys.
        version = conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0]

        self.assertEqual(version, 3)
        self.assertEqual(
            conn.execute("PRAGMA foreign_key_check").fetchall(),
            []
        )

        conn.close()

    def test_migration_is_idempotent(self):
        self.create_legacy_database()

        first = migrate_database(self.db_path)
        second = migrate_database(self.db_path)

        self.assertEqual(first["status"], "migrated")
        self.assertEqual(second["status"], "already_current")

        conn = sqlite3.connect(self.db_path)

        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
            2
        )

        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
            1
        )

        conn.close()

    def test_fresh_database_creation(self):
        result = migrate_database(self.db_path)

        self.assertEqual(result["status"], "migrated")
        self.assertEqual(result["steps_migrated"], 0)
        self.assertEqual(result["audit_entries_migrated"], 0)

        conn = sqlite3.connect(self.db_path)

        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

        for table in (
            "schema_version",
            "tasks",
            "plans",
            "checkpoints",
            "nodes",
            "actions",
            "audit_log"
        ):
            self.assertIn(table, tables)

        conn.close()

    def test_v2_to_v3_migration_preserves_actions_and_adds_task_scope(self):
        self.create_v2_database()

        result = migrate_database(self.db_path)

        self.assertEqual(result["status"], "migrated")

        conn = sqlite3.connect(self.db_path)

        # The existing action must survive the table rebuild.
        action = conn.execute(
            """
            SELECT action_id, task_id, action_type,
                   decision, approval_scope, result_status, created_at
            FROM actions
            WHERE action_id = ?
            """,
            ("action-v2-001",),
        ).fetchone()

        self.assertIsNotNone(action)
        self.assertEqual(action[0], "action-v2-001")
        self.assertEqual(action[1], "task-v2-001")
        self.assertEqual(action[2], "click")
        self.assertEqual(action[3], "approved")
        self.assertEqual(action[4], "session")
        self.assertEqual(action[5], "pending")
        self.assertEqual(action[6], "2026-12-20T10:00:00")
        # The audit history linked to that action must also survive.
        audit = conn.execute(
            """
            SELECT task_id, action_id, event_type, details_json
            FROM audit_log
            WHERE action_id = ?
            """,
            ("action-v2-001",),
        ).fetchone()

        self.assertIsNotNone(audit)
        self.assertEqual(audit[0], "task-v2-001")
        self.assertEqual(audit[1], "action-v2-001")
        self.assertEqual(audit[2], "safety_decision")
        self.assertEqual(
            audit[3],
            '{"policy_id": "test-policy"}',
        )

        # The new task approval scope must be accepted.
        conn.execute(
            """
            UPDATE actions
            SET approval_scope = 'task'
            WHERE action_id = ?
            """,
            ("action-v2-001",),
        )
        conn.commit()

        scope = conn.execute(
            "SELECT approval_scope FROM actions WHERE action_id = ?",
            ("action-v2-001",),
        ).fetchone()[0]

        self.assertEqual(scope, "task")

        # Invalid approval scopes must still be rejected.
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                """
                UPDATE actions
                SET approval_scope = 'invalid'
                WHERE action_id = ?
                """,
                ("action-v2-001",),
            )

        # The migration must finish at schema version 3.
        version = conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0]

        self.assertEqual(version, 3)

        # No broken foreign-key references.
        foreign_key_errors = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        self.assertEqual(foreign_key_errors, [])

        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
