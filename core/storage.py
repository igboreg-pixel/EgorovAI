from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


SCHEMA_VERSION = 3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    order_index INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL,
    instruction_path TEXT NOT NULL,
    tools_json TEXT NOT NULL,
    allowed_actions_json TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id TEXT PRIMARY KEY,
    workflow_name TEXT NOT NULL,
    status TEXT NOT NULL,
    is_demo INTEGER NOT NULL CHECK (is_demo IN (0, 1)),
    input_json TEXT NOT NULL,
    output_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    assigned_role TEXT NOT NULL REFERENCES agents(id),
    status TEXT NOT NULL CHECK (status IN (
        'BACKLOG', 'READY', 'IN_PROGRESS', 'WAITING_APPROVAL',
        'BLOCKED', 'REVIEW', 'DONE', 'FAILED'
    )),
    input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT NOT NULL DEFAULT '{}',
    parent_task_id TEXT REFERENCES tasks(id),
    workflow_run_id TEXT REFERENCES workflow_runs(id),
    is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_role ON tasks(assigned_role);
CREATE INDEX IF NOT EXISTS idx_tasks_workflow ON tasks(workflow_run_id);

CREATE TABLE IF NOT EXISTS task_dependencies (
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    depends_on_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, depends_on_task_id),
    CHECK (task_id <> depends_on_task_id)
);

CREATE TABLE IF NOT EXISTS task_transitions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    namespace TEXT NOT NULL,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    source_task_id TEXT REFERENCES tasks(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(namespace, key)
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT REFERENCES tasks(id),
    action TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')),
    requested_by TEXT NOT NULL,
    decided_by TEXT,
    decision_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT,
    consumed_at TEXT
);

CREATE TABLE IF NOT EXISTS budget_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    currency TEXT NOT NULL,
    hard_limit_usd REAL NOT NULL CHECK (hard_limit_usd >= 0),
    paid_external_requests_enabled INTEGER NOT NULL CHECK (paid_external_requests_enabled IN (0, 1)),
    last_known_balance_usd REAL,
    balance_status TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budget_ledger (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    task_id TEXT REFERENCES tasks(id),
    kind TEXT NOT NULL CHECK (kind IN ('RESERVATION', 'LOCAL_ZERO_COST')),
    estimated_usd REAL NOT NULL CHECK (estimated_usd >= 0),
    actual_usd REAL CHECK (actual_usd IS NULL OR actual_usd >= 0),
    status TEXT NOT NULL CHECK (status IN ('RESERVED', 'COMMITTED', 'RELEASED')),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    approval_id TEXT REFERENCES approvals(id),
    permit_hash TEXT,
    permit_consumed_at TEXT
);

CREATE TABLE IF NOT EXISTS provider_runs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    provider TEXT NOT NULL,
    role_id TEXT NOT NULL REFERENCES agents(id),
    mode TEXT NOT NULL CHECK (mode IN ('DRY_RUN', 'LIVE')),
    status TEXT NOT NULL CHECK (status IN (
        'PLANNED', 'DRY_RUN', 'RUNNING', 'SUCCEEDED', 'FAILED',
        'TIMED_OUT', 'BLOCKED_BUDGET', 'BLOCKED_POLICY'
    )),
    command_json TEXT NOT NULL,
    working_directory TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    estimated_usd REAL CHECK (estimated_usd IS NULL OR estimated_usd >= 0),
    actual_usd REAL CHECK (actual_usd IS NULL OR actual_usd >= 0),
    cost_status TEXT NOT NULL CHECK (cost_status IN (
        'NOT_APPLICABLE', 'ESTIMATED_ONLY', 'ACTUAL_REPORTED', 'UNAVAILABLE'
    )),
    reservation_id TEXT REFERENCES budget_ledger(id),
    usage_json TEXT NOT NULL DEFAULT '{}',
    response_json TEXT NOT NULL DEFAULT '{}',
    error_text TEXT NOT NULL DEFAULT '',
    exit_code INTEGER,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_provider_runs_task ON provider_runs(task_id);
CREATE INDEX IF NOT EXISTS idx_provider_runs_status ON provider_runs(status);

CREATE TABLE IF NOT EXISTS executor_lock (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    active_run_id TEXT REFERENCES provider_runs(id),
    acquired_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events(created_at);
"""


class SQLiteStorage:
    def __init__(self, database_path: Path | str):
        self.database_path = Path(database_path)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self, now: str) -> None:
        with self.connection() as connection:
            connection.executescript(SCHEMA_SQL)
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (1, now),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO budget_config(
                    id, currency, hard_limit_usd, paid_external_requests_enabled,
                    last_known_balance_usd, balance_status, updated_at
                ) VALUES (1, 'USD', 3.0, 1, 14.99, 'UNKNOWN_CURRENT_BALANCE', ?)
                """,
                (now,),
            )
            applied_versions = {
                int(row["version"])
                for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
            }
            if 2 not in applied_versions:
                connection.execute(
                    """
                    UPDATE budget_config
                    SET hard_limit_usd = 3.0,
                        paid_external_requests_enabled = 1,
                        updated_at = ?
                    WHERE id = 1
                      AND hard_limit_usd = 0.0
                      AND paid_external_requests_enabled = 0
                    """,
                    (now,),
                )
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (2, ?)",
                    (now,),
                )
            applied_versions = {
                int(row["version"])
                for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
            }
            if 3 not in applied_versions:
                approval_columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(approvals)").fetchall()
                }
                if "consumed_at" not in approval_columns:
                    connection.execute("ALTER TABLE approvals ADD COLUMN consumed_at TEXT")
                ledger_columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(budget_ledger)").fetchall()
                }
                if "approval_id" not in ledger_columns:
                    connection.execute(
                        "ALTER TABLE budget_ledger ADD COLUMN approval_id TEXT REFERENCES approvals(id)"
                    )
                if "permit_hash" not in ledger_columns:
                    connection.execute("ALTER TABLE budget_ledger ADD COLUMN permit_hash TEXT")
                if "permit_consumed_at" not in ledger_columns:
                    connection.execute(
                        "ALTER TABLE budget_ledger ADD COLUMN permit_consumed_at TEXT"
                    )
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_budget_permit_hash "
                    "ON budget_ledger(permit_hash) WHERE permit_hash IS NOT NULL"
                )
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (3, ?)",
                    (now,),
                )
            connection.execute(
                "INSERT OR IGNORE INTO executor_lock(id, active_run_id, acquired_at) VALUES (1, NULL, NULL)"
            )

