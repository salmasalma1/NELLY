import os
import sqlite3
import sys
import tempfile
import types
import unittest

from contextlib import closing
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
from unittest.mock import patch

from gateway.session import Session


class FakeGraph:
    def __init__(self, behavior="complete"):
        self.behavior = behavior

    def stream(self, init, config=None):
        if self.behavior == "cancel":
            raise KeyboardInterrupt()

        if self.behavior == "error":
            raise RuntimeError("fake graph failure")

        yield {"event": "fake"}

    def get_state(self, config):
        return types.SimpleNamespace(values={
            "task_id": config["configurable"]["thread_id"],
            "status": "completed",
            "plan_round": 1,
            "nodes": [],
            "superseded_nodes": [],
            "verifications": [],
        })


class SessionLifecycleTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "session_test.db"

        self.env_patch = patch.dict(os.environ, {
            "NELLY_DB": str(self.db_path),
            "NELLY_LIVE_INPUT": "0",
            "NELLY_PERSIST": "1",
        })
        self.env_patch.start()

        vision_module = types.ModuleType("vision")
        vision_module.vision_adapter = types.SimpleNamespace(
            warmup_async=lambda: None
        )

        self.vision_patch = patch.dict(
            sys.modules, {"vision": vision_module}
        )
        self.vision_patch.start()

        self.report_patch = patch(
            "gateway.session.final_report",
            return_value={"needs_user": False},
        )
        self.report_patch.start()

        self.render_patch = patch(
            "gateway.session.render",
            return_value="Fake task report",
        )
        self.render_patch.start()

    def tearDown(self):
        self.render_patch.stop()
        self.report_patch.stop()
        self.vision_patch.stop()
        self.env_patch.stop()
        self.temp_dir.cleanup()

    def get_task_status(self, session):
        with closing(sqlite3.connect(self.db_path)) as con:
            return con.execute(
                "SELECT status FROM tasks WHERE task_id = ?",
                (session.history[0]["task_id"],),
            ).fetchone()[0]

    def test_successful_session_is_persisted(self):
        session = Session(graph=FakeGraph("complete"), approver=None)

        result = session.submit("fake task")

        self.assertEqual(result["kind"], "report")
        self.assertEqual(self.get_task_status(session), "completed")
        self.assertFalse(session.running)

    def test_keyboard_interrupt_is_persisted_as_cancelled(self):
        session = Session(graph=FakeGraph("cancel"), approver=None)

        result = session.submit("fake cancellation task")

        self.assertEqual(result["kind"], "report")
        self.assertEqual(self.get_task_status(session), "cancelled")
        self.assertFalse(session.running)

    def test_unexpected_error_is_persisted_then_reraised(self):
        session = Session(graph=FakeGraph("error"), approver=None)

        with self.assertRaisesRegex(RuntimeError, "fake graph failure"):
            session.submit("fake failing task")

        with closing(sqlite3.connect(self.db_path)) as con:
            row = con.execute(
                "SELECT status FROM tasks"
            ).fetchone()

        self.assertEqual(row[0], "failed")
        self.assertFalse(session.running)


if __name__ == "__main__":
    unittest.main(verbosity=2)
