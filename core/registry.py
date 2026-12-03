from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .models import AgentRole
from .storage import SQLiteStorage
from .util import json_dumps, json_loads, utc_now


EXPECTED_ROLE_COUNT = 11


class RegistryValidationError(ValueError):
    pass


class AgentRegistry:
    def __init__(
        self,
        storage: SQLiteStorage,
        audit: AuditLog,
        project_root: Path,
        registry_path: Path | None = None,
    ):
        self.storage = storage
        self.audit = audit
        self.project_root = project_root.resolve()
        self.registry_path = registry_path or self.project_root / "agents" / "registry.json"

    def sync_from_file(self) -> list[AgentRole]:
        payload = json.loads(self.registry_path.read_text(encoding="utf-8"))
        roles = payload.get("roles", [])
        self._validate_payload(roles)
        now = utc_now()
        with self.storage.connection() as connection:
            for role in roles:
                connection.execute(
                    """
                    INSERT INTO agents(
                        id, order_index, name, instruction_path, tools_json,
                        allowed_actions_json, active, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        order_index=excluded.order_index,
                        name=excluded.name,
                        instruction_path=excluded.instruction_path,
                        tools_json=excluded.tools_json,
                        allowed_actions_json=excluded.allowed_actions_json,
                        active=1,
                        updated_at=excluded.updated_at
                    """,
                    (
                        role["id"],
                        role["order"],
                        role["name"],
                        role["instruction_path"],
                        json_dumps(role["tools"]),
                        json_dumps(role["allowed_actions"]),
                        now,
                    ),
                )
        self.audit.record(
            actor="system",
            action="registry.synced",
            object_type="agent_registry",
            details={"role_count": len(roles), "source": str(self.registry_path)},
        )
        return self.list()

    def _validate_payload(self, roles: list[dict[str, Any]]) -> None:
        if len(roles) != EXPECTED_ROLE_COUNT:
            raise RegistryValidationError(
                f"В реестре должно быть {EXPECTED_ROLE_COUNT} ролей, найдено {len(roles)}"
            )
        ids = [role.get("id") for role in roles]
        orders = [role.get("order") for role in roles]
        if len(set(ids)) != len(ids) or len(set(orders)) != len(orders):
            raise RegistryValidationError("ID и порядковые номера ролей должны быть уникальны")
        if sorted(orders) != list(range(1, EXPECTED_ROLE_COUNT + 1)):
            raise RegistryValidationError("Порядковые номера ролей должны быть от 1 до 11")
        required = {"id", "order", "name", "instruction_path", "tools", "allowed_actions"}
        for role in roles:
            missing = required - role.keys()
            if missing:
                raise RegistryValidationError(f"В роли {role.get('id')} отсутствуют поля: {missing}")
            instruction = (self.project_root / role["instruction_path"]).resolve()
            try:
                instruction.relative_to(self.project_root)
            except ValueError as exc:
                raise RegistryValidationError("Инструкция роли находится вне проекта") from exc
            if not instruction.is_file():
                raise RegistryValidationError(f"Не найдена инструкция роли: {instruction}")

    def get(self, role_id: str) -> AgentRole:
        with self.storage.connection() as connection:
            row = connection.execute("SELECT * FROM agents WHERE id = ?", (role_id,)).fetchone()
        if row is None:
            raise KeyError(f"Неизвестная роль: {role_id}")
        return self._to_role(row)

    def list(self, active_only: bool = True) -> list[AgentRole]:
        query = "SELECT * FROM agents"
        parameters: tuple[Any, ...] = ()
        if active_only:
            query += " WHERE active = ?"
            parameters = (1,)
        query += " ORDER BY order_index"
        with self.storage.connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._to_role(row) for row in rows]

    @staticmethod
    def _to_role(row: Any) -> AgentRole:
        return AgentRole(
            id=row["id"],
            order_index=row["order_index"],
            name=row["name"],
            instruction_path=row["instruction_path"],
            tools=tuple(json_loads(row["tools_json"])),
            allowed_actions=tuple(json_loads(row["allowed_actions_json"])),
            active=bool(row["active"]),
        )

