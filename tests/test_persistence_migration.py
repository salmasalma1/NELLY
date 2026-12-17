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

        self.assertEqual(version, 2)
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
            "schema_version", "tasks", "plans", "checkpoints",
            "nodes", "actions", "audit_log"
        ):
            self.assertIn(table, tables)

        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
