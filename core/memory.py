from __future__ import annotations

from typing import Any
from uuid import uuid4

from .audit import AuditLog
from .security import sanitize
from .storage import SQLiteStorage
from .util import json_dumps, json_loads, utc_now


class MemoryManager:
    def __init__(self, storage: SQLiteStorage, audit: AuditLog):
        self.storage = storage
        self.audit = audit

    def remember(
        self,
        namespace: str,
        key: str,
        value: Any,
        *,
        source_task_id: str | None = None,
        actor: str = "coordinator",
    ) -> None:
        now = utc_now()
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO memories(id, namespace, key, value_json, source_task_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(namespace, key) DO UPDATE SET
                    value_json=excluded.value_json,
                    source_task_id=excluded.source_task_id,
                    updated_at=excluded.updated_at
                """,
                (str(uuid4()), namespace, key, json_dumps(sanitize(value)), source_task_id, now, now),
            )
        self.audit.record(
            actor=actor,
            action="memory.saved",
            object_type="memory",
            object_id=f"{namespace}:{key}",
            details={"source_task_id": source_task_id},
        )

    def recall(self, namespace: str, key: str) -> Any | None:
        with self.storage.connection() as connection:
            row = connection.execute(
                "SELECT value_json FROM memories WHERE namespace = ? AND key = ?",
                (namespace, key),
            ).fetchone()
        return None if row is None else json_loads(row["value_json"])

    def list_namespace(self, namespace: str) -> dict[str, Any]:
        with self.storage.connection() as connection:
            rows = connection.execute(
                "SELECT key, value_json FROM memories WHERE namespace = ? ORDER BY key",
                (namespace,),
            ).fetchall()
        return {row["key"]: json_loads(row["value_json"]) for row in rows}

