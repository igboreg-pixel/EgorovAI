from __future__ import annotations

from typing import Any
from uuid import uuid4

from .security import sanitize
from .storage import SQLiteStorage
from .util import json_dumps, json_loads, utc_now


class AuditLog:
    def __init__(self, storage: SQLiteStorage):
        self.storage = storage

    def record(
        self,
        *,
        actor: str,
        action: str,
        object_type: str,
        object_id: str | None = None,
        details: dict[str, Any] | None = None,
        severity: str = "INFO",
    ) -> str:
        event_id = str(uuid4())
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO audit_events(
                    id, actor, action, object_type, object_id, severity, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    actor,
                    action,
                    object_type,
                    object_id,
                    severity,
                    json_dumps(sanitize(details or {})),
                    utc_now(),
                ),
            )
        return event_id

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.storage.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM audit_events ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                **dict(row),
                "details": json_loads(row["details_json"]),
            }
            for row in rows
        ]

