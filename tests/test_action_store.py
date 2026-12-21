
import os
import sys
import sqlite3
import tempfile
import unittest

from pathlib import Path
from contextlib import closing
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from persistence import action_store


class ActionStoreTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(
            Path(self.temp_dir.name) / "test_agent.db"
        )

        self.env = patch.dict(
            os.environ,
            {
                "NELLY_DB": self.db_path,
                "NELLY_PERSIST": "1",
                "NELLY_LIVE_INPUT": "0",
            },
        )
        self.env.start()

        action_store._ensure_database()

        self.request = {
            "action_id": "test-action-001",
            "task_id": "test-task-001",
            "execution_mode": "dry_run",
            "action_type": "click",
            "target_element_id": "element-001",
            "risk_level": "low",
            "node_id": "node-001",
        }

    def tearDown(self):
        self.env.stop()
        self.temp_dir.cleanup()

    def _get_action(self, query, parameters=()):
        with closing(sqlite3.connect(self.db_path)) as con:
            return con.execute(query, parameters).fetchone()

    def test_action_without_safety_decision_is_rejected(self):
        with self.assertRaisesRegex(
            action_store.ActionPersistenceError,
            "no persisted safety decision",
        ):
            action_store.record_action_intent(
                self.request,
                "desktop",
            )

        row = self._get_action(
            "SELECT action_id FROM actions WHERE action_id = ?",
            (self.request["action_id"],),
        )

        self.assertIsNone(row)

    def _approve_action(self):
        return action_store.record_safety_decision(
            self.request,
            {
                "decision": "approved",
                "policy_id": "test-policy",
                "policy_mode": "test",
            },
        )
    def test_records_action_intent(self):
        self._approve_action()
        saved = action_store.record_action_intent(
            self.request,
            "desktop",
        )

        self.assertTrue(saved)

        row = self._get_action(
            """
            SELECT action_id, task_id, action_type,
                   result_status, executor, execution_mode
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertIsNotNone(row)
        self.assertEqual(row[0], "test-action-001")
        self.assertEqual(row[1], "test-task-001")
        self.assertEqual(row[2], "click")
        self.assertEqual(row[3], "pending")
        self.assertEqual(row[4], "desktop")
        self.assertEqual(row[5], "dry_run")

    def test_duplicate_intent_is_rejected(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        with self.assertRaises(
            action_store.DuplicateActionIntentError
        ):
            action_store.record_action_intent(
                self.request,
                "desktop",
            )

    def test_records_successful_live_outcome(self):
        with patch.dict(
            os.environ,
            {"NELLY_LIVE_INPUT": "1"},
        ):
            self.request["execution_mode"] = "live"
            self._approve_action()
            action_store.record_action_intent(
                self.request,
                "desktop",
            )

            result = {
                "status": "success",
                "duration_ms": 120,
                "output": {},
            }

            saved = action_store.record_action_outcome(
                self.request,
                "desktop",
                result=result,
            )

        self.assertTrue(saved)

        row = self._get_action(
            """
            SELECT result_status, latency_ms, completed_at
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "success")
        self.assertEqual(row[1], 120)
        self.assertIsNotNone(row[2])

    def test_uncertain_outcome_is_unknown(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        action_store.record_action_outcome(
            self.request,
            "desktop",
            unknown=True,
        )

        row = self._get_action(
            """
            SELECT result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "dry_run")

    def test_explicit_dry_run_outcome_is_not_success(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        action_store.record_action_outcome(
            self.request,
            "desktop",
            result={
                "status": "dry_run",
                "output": {"dry_run": True},
            },
        )

        row = self._get_action(
            """
            SELECT result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "dry_run")

    def test_dry_run_cannot_be_marked_success(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        # Even if the executor incorrectly returns success,
        # the persisted intent is still a dry-run action.
        action_store.record_action_outcome(
            self.request,
            "desktop",
            result={
                "status": "success",
                "duration_ms": 100,
                "output": {},
            },
        )

        row = self._get_action(
            """
            SELECT result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "dry_run")


    def test_dry_run_preserves_failed_outcome(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        action_store.record_action_outcome(
            self.request,
            "desktop",
            result={
                "status": "failed",
                "output": {},
            },
        )

        row = self._get_action(
            """
            SELECT result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "failed")

    def test_dry_run_preserves_blocked_outcome(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        action_store.record_action_outcome(
            self.request,
            "desktop",
            result={
                "status": "blocked",
                "output": {},
            },
        )

        row = self._get_action(
            """
            SELECT result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "blocked")

    def test_dry_run_preserves_cancelled_outcome(self):
        self._approve_action()
        action_store.record_action_intent(
            self.request,
            "desktop",
        )

        action_store.record_action_outcome(
            self.request,
            "desktop",
            result={
                "status": "cancelled",
                "output": {},
            },
        )

        row = self._get_action(
            """
            SELECT result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertEqual(row[0], "cancelled")


    def test_blocked_safety_decision_is_persisted(self):
        verdict = {
            "decision": "blocked",
            "reason": "Action is outside the allowed policy",
            "reject_code": "outside_policy",
            "policy_id": "test-policy",
            "policy_mode": "strict",
        }

        saved = action_store.record_safety_decision(
            self.request,
            verdict,
        )

        self.assertTrue(saved)

        row = self._get_action(
            """
            SELECT decision, reject_code, result_status
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertIsNotNone(row)
        self.assertEqual(row[0], "blocked")
        self.assertEqual(row[1], "outside_policy")
        self.assertEqual(row[2], "blocked")

    def test_session_approval_is_persisted(self):
        verdict = {
            "decision": "approved",
            "reason": "Approved for this session",
            "approval_scope": "session",
            "approval_id": "test-approval-001",
            "policy_id": "test-policy",
            "policy_mode": "approval_required",
        }

        saved = action_store.record_safety_decision(
            self.request,
            verdict,
        )

        self.assertTrue(saved)

        row = self._get_action(
            """
            SELECT decision, approval_scope, approval_id
            FROM actions
            WHERE action_id = ?
            """,
            (self.request["action_id"],),
        )

        self.assertIsNotNone(row)
        self.assertEqual(row[0], "approved")
        self.assertEqual(row[1], "session")
        self.assertEqual(row[2], "test-approval-001")



if __name__ == "__main__":
    unittest.main(verbosity=2)
