from __future__ import annotations

import math
import hashlib
import secrets
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from .approvals import ApprovalManager, ApprovalRequired, CriticalAction
from .audit import AuditLog
from .storage import SQLiteStorage
from .util import utc_now


class BudgetExceededError(RuntimeError):
    pass


class InvalidPaidRequestPermit(PermissionError):
    pass


_PERMIT_ISSUER = object()


class PaidRequestPermit:
    """Opaque one-use capability issued only by BudgetManager."""

    __slots__ = (
        "__manager",
        "__token",
        "__reservation_id",
        "__task_id",
        "__provider",
        "__estimated_usd",
    )

    def __init__(
        self,
        *,
        issuer: object,
        manager: BudgetManager,
        token: str,
        reservation_id: str,
        task_id: str,
        provider: str,
        estimated_usd: float,
    ):
        if issuer is not _PERMIT_ISSUER:
            raise InvalidPaidRequestPermit("PaidRequestPermit может выдать только Budget Manager")
        self.__manager = manager
        self.__token = token
        self.__reservation_id = reservation_id
        self.__task_id = task_id
        self.__provider = provider
        self.__estimated_usd = estimated_usd

    @property
    def reservation_id(self) -> str:
        return self.__reservation_id

    @property
    def estimated_usd(self) -> float:
        return self.__estimated_usd

    def consume(self, *, provider: str, task_id: str) -> None:
        self.__manager.consume_paid_request_permit(
            self,
            provider=provider,
            task_id=task_id,
        )

    def settle(
        self,
        *,
        actual_usd: float | None,
        cost_source: str | None,
        outcome: str,
    ) -> str:
        return self.__manager.settle_paid_request_permit(
            self,
            actual_usd=actual_usd,
            cost_source=cost_source,
            outcome=outcome,
        )

    def _authority(self, manager: BudgetManager) -> tuple[str, str, str, str]:
        if manager is not self.__manager:
            raise InvalidPaidRequestPermit("Permit выдан другим Budget Manager")
        return self.__token, self.__reservation_id, self.__task_id, self.__provider

    def __repr__(self) -> str:
        return (
            "PaidRequestPermit("
            f"reservation_id={self.__reservation_id!r}, task_id={self.__task_id!r}, "
            f"provider={self.__provider!r}, estimated_usd={self.__estimated_usd!r}, "
            "token=[REDACTED])"
        )


@dataclass(frozen=True, slots=True)
class BudgetDecision:
    allowed: bool
    reason: str
    committed_usd: float
    reserved_usd: float
    hard_limit_usd: float


class BudgetManager:
    def __init__(self, storage: SQLiteStorage, audit: AuditLog):
        self.storage = storage
        self.audit = audit

    def summary(self) -> dict[str, Any]:
        with self.storage.connection() as connection:
            config = dict(connection.execute("SELECT * FROM budget_config WHERE id = 1").fetchone())
            totals = connection.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'COMMITTED' THEN actual_usd ELSE 0 END), 0) committed,
                    COALESCE(SUM(CASE WHEN status = 'RESERVED' THEN estimated_usd ELSE 0 END), 0) reserved
                FROM budget_ledger
                """
            ).fetchone()
        config["committed_usd"] = float(totals["committed"])
        config["reserved_usd"] = float(totals["reserved"])
        config["available_under_limit_usd"] = max(
            0.0,
            float(config["hard_limit_usd"]) - config["committed_usd"] - config["reserved_usd"],
        )
        config["paid_external_requests_enabled"] = bool(config["paid_external_requests_enabled"])
        return config

    def evaluate(self, estimated_usd: float) -> BudgetDecision:
        if not math.isfinite(estimated_usd) or estimated_usd < 0:
            raise ValueError("Оценка расходов должна быть конечным неотрицательным числом")
        summary = self.summary()
        if estimated_usd == 0:
            return BudgetDecision(
                True,
                "Локальная операция без стоимости разрешена",
                summary["committed_usd"],
                summary["reserved_usd"],
                float(summary["hard_limit_usd"]),
            )
        if summary["reserved_usd"] > 0:
            reason = (
                "Есть незакрытая платная резервация: фактический остаток "
                "внутреннего лимита нельзя подтвердить"
            )
            allowed = False
        elif not summary["paid_external_requests_enabled"]:
            reason = "Платные внешние запросы отключены политикой"
            allowed = False
        elif summary["committed_usd"] + summary["reserved_usd"] + estimated_usd > summary["hard_limit_usd"]:
            reason = "Оценка превышает жёсткий лимит бюджета"
            allowed = False
        else:
            reason = "Запрос укладывается в подтверждённый лимит"
            allowed = True
        return BudgetDecision(
            allowed,
            reason,
            summary["committed_usd"],
            summary["reserved_usd"],
            float(summary["hard_limit_usd"]),
        )

    def reserve(
        self,
        *,
        provider: str,
        estimated_usd: float,
        task_id: str | None,
        note: str = "",
    ) -> str:
        if estimated_usd > 0:
            raise InvalidPaidRequestPermit(
                "Платная резервация создаётся только через issue_paid_request_permit()"
            )
        decision = self.evaluate(estimated_usd)
        if not decision.allowed:
            self.audit.record(
                actor="budget_manager",
                action="budget.denied",
                object_type="budget",
                object_id=task_id,
                details={"provider": provider, "estimated_usd": estimated_usd, "reason": decision.reason},
                severity="CRITICAL",
            )
            raise BudgetExceededError(decision.reason)
        ledger_id = str(uuid4())
        now = utc_now()
        kind = "LOCAL_ZERO_COST" if estimated_usd == 0 else "RESERVATION"
        status = "COMMITTED" if estimated_usd == 0 else "RESERVED"
        actual = 0.0 if estimated_usd == 0 else None
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO budget_ledger(
                    id, provider, task_id, kind, estimated_usd, actual_usd,
                    status, note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ledger_id, provider, task_id, kind, estimated_usd, actual, status, note, now, now),
            )
        self.audit.record(
            actor="budget_manager",
            action="budget.recorded",
            object_type="budget_ledger",
            object_id=ledger_id,
            details={"provider": provider, "estimated_usd": estimated_usd, "status": status},
        )
        return ledger_id

    def issue_paid_request_permit(
        self,
        *,
        provider: str,
        estimated_usd: float,
        task_id: str,
        approval_id: str,
        approvals: ApprovalManager,
        note: str = "",
    ) -> PaidRequestPermit:
        if not math.isfinite(estimated_usd) or estimated_usd <= 0:
            raise BudgetExceededError(
                "Платный permit требует конечную положительную предварительную оценку"
            )
        if approvals.storage.database_path.resolve() != self.storage.database_path.resolve():
            raise InvalidPaidRequestPermit("Approval Manager использует другую базу")

        ledger_id = str(uuid4())
        raw_token = secrets.token_urlsafe(32)
        permit_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now = utc_now()
        with self.storage.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            approval = connection.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            if approval is None:
                raise ApprovalRequired("LIVE-подтверждение владельца не найдено")
            if (
                approval["action"] != CriticalAction.PAID_EXTERNAL_REQUEST.value
                or approval["status"] != "APPROVED"
                or approval["decided_by"] != "owner"
            ):
                raise ApprovalRequired("Нет APPROVED owner-подтверждения для платного запроса")
            if approval["consumed_at"] is not None:
                raise ApprovalRequired("LIVE-подтверждение владельца уже использовано")
            if approval["task_id"] is not None and approval["task_id"] != task_id:
                raise ApprovalRequired("LIVE-подтверждение относится к другой задаче")

            config = connection.execute("SELECT * FROM budget_config WHERE id = 1").fetchone()
            totals = connection.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'COMMITTED' THEN actual_usd ELSE 0 END), 0) committed,
                    COALESCE(SUM(CASE WHEN status = 'RESERVED' THEN estimated_usd ELSE 0 END), 0) reserved
                FROM budget_ledger
                """
            ).fetchone()
            committed = float(totals["committed"])
            reserved = float(totals["reserved"])
            hard_limit = float(config["hard_limit_usd"])
            if reserved > 0:
                raise BudgetExceededError(
                    "Есть незакрытая платная резервация; достоверный остаток неизвестен"
                )
            if not bool(config["paid_external_requests_enabled"]):
                raise BudgetExceededError("Платные внешние запросы отключены политикой")
            if committed + reserved + estimated_usd > hard_limit:
                raise BudgetExceededError("Оценка превышает внутренний лимит бюджета")

            consumed = connection.execute(
                """
                UPDATE approvals SET consumed_at = ?
                WHERE id = ? AND status = 'APPROVED' AND consumed_at IS NULL
                """,
                (now, approval_id),
            )
            if consumed.rowcount != 1:
                raise ApprovalRequired("LIVE-подтверждение уже использовано конкурентно")
            connection.execute(
                """
                INSERT INTO budget_ledger(
                    id, provider, task_id, kind, estimated_usd, actual_usd,
                    status, note, created_at, updated_at, approval_id,
                    permit_hash, permit_consumed_at
                ) VALUES (?, ?, ?, 'RESERVATION', ?, NULL, 'RESERVED', ?, ?, ?, ?, ?, NULL)
                """,
                (
                    ledger_id,
                    provider,
                    task_id,
                    estimated_usd,
                    note,
                    now,
                    now,
                    approval_id,
                    permit_hash,
                ),
            )

        self.audit.record(
            actor="budget_manager",
            action="budget.paid_permit_issued",
            object_type="budget_ledger",
            object_id=ledger_id,
            details={
                "provider": provider,
                "task_id": task_id,
                "approval_id": approval_id,
                "estimated_usd": estimated_usd,
            },
            severity="WARNING",
        )
        return PaidRequestPermit(
            issuer=_PERMIT_ISSUER,
            manager=self,
            token=raw_token,
            reservation_id=ledger_id,
            task_id=task_id,
            provider=provider,
            estimated_usd=estimated_usd,
        )

    def consume_paid_request_permit(
        self,
        permit: PaidRequestPermit,
        *,
        provider: str,
        task_id: str,
    ) -> None:
        if not isinstance(permit, PaidRequestPermit):
            raise InvalidPaidRequestPermit("Исполнитель не получил PaidRequestPermit")
        raw_token, reservation_id, permitted_task_id, permitted_provider = permit._authority(self)
        if task_id != permitted_task_id or provider != permitted_provider:
            raise InvalidPaidRequestPermit("Permit выдан для другой задачи или provider")
        permit_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now = utc_now()
        with self.storage.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE budget_ledger SET permit_consumed_at = ?, updated_at = ?
                WHERE id = ? AND provider = ? AND task_id = ?
                  AND status = 'RESERVED' AND permit_hash = ?
                  AND permit_consumed_at IS NULL
                """,
                (now, now, reservation_id, provider, task_id, permit_hash),
            )
            if cursor.rowcount != 1:
                raise InvalidPaidRequestPermit("Permit недействителен или уже использован")
        self.audit.record(
            actor="budget_manager",
            action="budget.paid_permit_consumed",
            object_type="budget_ledger",
            object_id=reservation_id,
            details={"provider": provider, "task_id": task_id},
            severity="WARNING",
        )

    def settle_paid_request_permit(
        self,
        permit: PaidRequestPermit,
        *,
        actual_usd: float | None,
        cost_source: str | None,
        outcome: str,
    ) -> str:
        if not isinstance(permit, PaidRequestPermit):
            raise InvalidPaidRequestPermit("Исполнитель не получил PaidRequestPermit")
        _raw_token, reservation_id, _task_id, _provider = permit._authority(self)
        if actual_usd is not None:
            self.commit(reservation_id, actual_usd)
            return "ACTUAL_REPORTED"
        self.annotate_reservation(
            reservation_id,
            f"{outcome}: actual USD unavailable; estimate remains reserved",
        )
        self.audit.record(
            actor="budget_manager",
            action="budget.paid_permit_cost_unavailable",
            object_type="budget_ledger",
            object_id=reservation_id,
            details={"cost_source": cost_source, "outcome": outcome},
            severity="WARNING",
        )
        return "ESTIMATED_ONLY"

    def commit(self, reservation_id: str, actual_usd: float) -> None:
        if not math.isfinite(actual_usd) or actual_usd < 0:
            raise ValueError("Фактические расходы должны быть конечным неотрицательным числом")
        with self.storage.connection() as connection:
            row = connection.execute(
                "SELECT * FROM budget_ledger WHERE id = ?", (reservation_id,)
            ).fetchone()
        if row is None or row["status"] != "RESERVED":
            raise ValueError("Активная резервация не найдена")
        if row["permit_consumed_at"] is None:
            raise InvalidPaidRequestPermit("Нельзя commit платный резерв до использования permit")
        summary = self.summary()
        exposure_after = (
            summary["committed_usd"]
            + summary["reserved_usd"]
            - float(row["estimated_usd"])
            + actual_usd
        )
        exceeds_limit = exposure_after > summary["hard_limit_usd"]
        with self.storage.connection() as connection:
            connection.execute(
                """
                UPDATE budget_ledger SET actual_usd = ?, status = 'COMMITTED', updated_at = ?
                WHERE id = ? AND status = 'RESERVED'
                """,
                (actual_usd, utc_now(), reservation_id),
            )
        self.audit.record(
            actor="budget_manager",
            action="budget.committed",
            object_type="budget_ledger",
            object_id=reservation_id,
            details={
                "actual_usd": actual_usd,
                "estimated_usd": float(row["estimated_usd"]),
                "exceeds_internal_limit": exceeds_limit,
            },
            severity="CRITICAL" if exceeds_limit else "INFO",
        )

    def release(self, reservation_id: str, note: str = "") -> None:
        with self.storage.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE budget_ledger SET status = 'RELEASED', note = ?, updated_at = ?
                WHERE id = ? AND status = 'RESERVED'
                """,
                (note, utc_now(), reservation_id),
            )
        if cursor.rowcount != 1:
            raise ValueError("Активная резервация не найдена")

    def annotate_reservation(self, reservation_id: str, note: str) -> None:
        with self.storage.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE budget_ledger SET note = ?, updated_at = ?
                WHERE id = ? AND status = 'RESERVED'
                """,
                (note, utc_now(), reservation_id),
            )
        if cursor.rowcount != 1:
            raise ValueError("Активная резервация не найдена")
        self.audit.record(
            actor="budget_manager",
            action="budget.reservation_annotated",
            object_type="budget_ledger",
            object_id=reservation_id,
            details={"note": note},
            severity="WARNING",
        )

    def configure(
        self,
        *,
        hard_limit_usd: float,
        paid_external_requests_enabled: bool,
        approval_id: str,
        approvals: ApprovalManager,
    ) -> None:
        approvals.require_approved(CriticalAction.CHANGE_BUDGET_POLICY.value, approval_id)
        if hard_limit_usd < 0:
            raise ValueError("Лимит не может быть отрицательным")
        with self.storage.connection() as connection:
            connection.execute(
                """
                UPDATE budget_config
                SET hard_limit_usd = ?, paid_external_requests_enabled = ?, updated_at = ?
                WHERE id = 1
                """,
                (hard_limit_usd, int(paid_external_requests_enabled), utc_now()),
            )
        self.audit.record(
            actor="owner",
            action="budget.policy_changed",
            object_type="budget",
            details={
                "hard_limit_usd": hard_limit_usd,
                "paid_external_requests_enabled": paid_external_requests_enabled,
                "approval_id": approval_id,
            },
            severity="CRITICAL",
        )

