
-- NELLY application database schema.
-- Version 3: adds task-level approval scope.
-- LangGraph checkpoints remain in a separate database.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_version (
    version       INTEGER PRIMARY KEY,
    applied_at    TEXT NOT NULL,
    description   TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id             TEXT PRIMARY KEY,
    session_id          TEXT,
    source              TEXT,
    status              TEXT NOT NULL DEFAULT 'planning',
    execution_mode      TEXT NOT NULL DEFAULT 'dry_run'
                        CHECK (execution_mode IN ('live', 'dry_run')),
    is_test             INTEGER NOT NULL DEFAULT 0
                        CHECK (is_test IN (0, 1)),
    request_fingerprint TEXT,
    goal_summary        TEXT,
    provider            TEXT,
    model               TEXT,
    input_tokens        INTEGER,
    output_tokens       INTEGER,
    created_at          TEXT NOT NULL,
    started_at          TEXT,
    completed_at        TEXT,
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plans (
    plan_id       TEXT PRIMARY KEY,
    task_id       TEXT NOT NULL,
    round         INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'created',
    created_at    TEXT NOT NULL,
    completed_at  TEXT,
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);

-- Preserve the existing checkpoint API and column names.
CREATE TABLE IF NOT EXISTS checkpoints (
    checkpoint_id     TEXT PRIMARY KEY,
    session_id        TEXT,
    task_id           TEXT,
    step_number       INTEGER,
    agent_state_json  TEXT,
    created_at        TEXT
);

CREATE TABLE IF NOT EXISTS nodes (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id             TEXT,
    task_id             TEXT,
    checkpoint_id       TEXT,
    legacy_row_id       INTEGER,
    legacy_step_id      INTEGER,
    node_id             TEXT NOT NULL,
    round               INTEGER NOT NULL DEFAULT 1,
    node_name           TEXT,
    description         TEXT,
    app                 TEXT,
    flag                TEXT,
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN (
                            'pending', 'running', 'awaiting_approval',
                            'succeeded', 'verified', 'failed',
                            'needs_input', 'cancelled', 'dry_run',
                            'superseded', 'denied', 'skipped'
                        )),
    legacy_status       TEXT,
    bbox_norm           TEXT,
    confidence          REAL,
    source              TEXT,
    verify_passed       INTEGER,
    verify_reason       TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    FOREIGN KEY (plan_id) REFERENCES plans(plan_id),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id),
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(checkpoint_id),
    UNIQUE (plan_id, node_id)
);

CREATE TABLE IF NOT EXISTS actions (
    action_id       TEXT PRIMARY KEY,
    checkpoint_id   TEXT,
    task_id         TEXT NOT NULL,
    plan_id         TEXT,
    node_id         TEXT,
    action_type     TEXT NOT NULL,
    element_id      TEXT,
    risk_level      TEXT,
    decision        TEXT NOT NULL DEFAULT 'not_required'
                    CHECK (decision IN (
                        'approved', 'rejected',
                        'needs_user_approval', 'blocked', 'not_required'
                    )),
    policy_id       TEXT,
    policy_mode     TEXT,
    approval_id     TEXT,
    approval_scope  TEXT
                    CHECK (approval_scope IS NULL OR
                           approval_scope IN ('once', 'session', 'task', 'always')),
    proposal_hash   TEXT,
    reason          TEXT,
    reject_code     TEXT,
    result_status   TEXT NOT NULL DEFAULT 'pending'
                    CHECK (result_status IN (
                        'pending', 'success', 'failed', 'partial',
                        'blocked', 'cancelled', 'awaiting_confirmation',
                        'unknown', 'dry_run'
                    )),
    executor        TEXT,
    execution_mode  TEXT,
    evidence_json   TEXT,
    screenshot_ref  TEXT,
    latency_ms      INTEGER,
    created_at      TEXT NOT NULL,
    started_at      TEXT,
    completed_at    TEXT,
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(checkpoint_id),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id),
    FOREIGN KEY (plan_id) REFERENCES plans(plan_id)
);

-- Retain the original audit columns for compatibility.
CREATE TABLE IF NOT EXISTS audit_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    checkpoint_id     TEXT,
    safety_decision   TEXT,
    latency_ms        INTEGER,
    created_at        TEXT,
    task_id           TEXT,
    action_id         TEXT,
    event_type        TEXT,
    details_json      TEXT,
    FOREIGN KEY (checkpoint_id) REFERENCES checkpoints(checkpoint_id),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);

CREATE INDEX IF NOT EXISTS idx_checkpoints_session
    ON checkpoints(session_id);

CREATE INDEX IF NOT EXISTS idx_checkpoints_task
    ON checkpoints(task_id);

CREATE INDEX IF NOT EXISTS idx_tasks_session
    ON tasks(session_id);

CREATE INDEX IF NOT EXISTS idx_tasks_status
    ON tasks(status);

CREATE INDEX IF NOT EXISTS idx_plans_task
    ON plans(task_id);

CREATE INDEX IF NOT EXISTS idx_nodes_plan
    ON nodes(plan_id);

CREATE INDEX IF NOT EXISTS idx_nodes_task
    ON nodes(task_id);

CREATE INDEX IF NOT EXISTS idx_nodes_checkpoint
    ON nodes(checkpoint_id);

CREATE INDEX IF NOT EXISTS idx_actions_task
    ON actions(task_id);

CREATE INDEX IF NOT EXISTS idx_actions_plan_node
    ON actions(plan_id, node_id);

CREATE INDEX IF NOT EXISTS idx_actions_result
    ON actions(result_status);

CREATE INDEX IF NOT EXISTS idx_audit_task
    ON audit_log(task_id);

CREATE INDEX IF NOT EXISTS idx_audit_action
    ON audit_log(action_id);

INSERT OR IGNORE INTO schema_version (version, applied_at, description)
VALUES (3, datetime('now'), 'NELLY persistence schema v3: task approval scope');