from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .app import create_app
from .approvals import CRITICAL_ACTIONS
from .providers.codex_adapter import CodexAdapter
from .statuses import TaskStatus


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m core",
        description="Egorov AI Core — локальный координатор",
    )
    parser.add_argument("--root", type=Path, help="Корень проекта (по умолчанию определяется автоматически)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Создать/обновить локальную схему и реестр")
    subparsers.add_parser("roles", help="Показать 11 зарегистрированных ролей")
    subparsers.add_parser("doctor", help="Безопасно проверить локальную среду")
    subparsers.add_parser("budget", help="Показать бюджетную политику")

    dry_run = subparsers.add_parser("dry-run", help="Запустить DEMO workflow без API")
    dry_run.add_argument("--game-title", default="Последний узел: Аварийный протокол")
    dry_run.add_argument(
        "--brief",
        default="Проверить гипотезу ниши, оригинальность, рамки MVP и игровую концепцию.",
    )

    tasks = subparsers.add_parser("tasks", help="Показать очередь задач")
    tasks.add_argument("--status", choices=[status.value for status in TaskStatus])
    tasks.add_argument("--limit", type=int, default=100)

    task_show = subparsers.add_parser("task-show", help="Показать задачу")
    task_show.add_argument("task_id")

    task_create = subparsers.add_parser("task-create", help="Создать локальную задачу")
    task_create.add_argument("--title", required=True)
    task_create.add_argument("--role", required=True)
    task_create.add_argument("--input-json", default="{}")
    task_create.add_argument("--ready", action="store_true")

    approvals = subparsers.add_parser("approvals", help="Показать подтверждения")
    approvals.add_argument("--status", choices=["PENDING", "APPROVED", "REJECTED", "CANCELLED"])

    approval_request = subparsers.add_parser("approval-request", help="Записать запрос владельцу")
    approval_request.add_argument("--action", required=True, choices=sorted(CRITICAL_ACTIONS))
    approval_request.add_argument("--description", required=True)
    approval_request.add_argument("--task-id")

    approval_decide = subparsers.add_parser("approval-decide", help="Записать решение владельца")
    approval_decide.add_argument("approval_id")
    decision = approval_decide.add_mutually_exclusive_group(required=True)
    decision.add_argument("--approve", action="store_true")
    decision.add_argument("--reject", action="store_true")
    approval_decide.add_argument("--note", default="")

    audit = subparsers.add_parser("audit", help="Показать журнал")
    audit.add_argument("--limit", type=int, default=50)

    executions = subparsers.add_parser("executions", help="Показать историю Codex/Provider запусков")
    executions.add_argument("--limit", type=int, default=50)

    subparsers.add_parser("executor-status", help="Показать блокировку единственного executor")

    agent_run = subparsers.add_parser(
        "agent-run",
        help="Подготовить DRY-RUN или явно запустить одну роль через Codex CLI",
    )
    agent_run.add_argument("--role", required=True)
    agent_run.add_argument("--title", required=True)
    agent_run.add_argument("--input-json", default="{}")
    agent_run.add_argument("--brief", help="Краткое задание без JSON-экранирования")
    agent_run.add_argument("--context-task-id", action="append", default=[])
    agent_run.add_argument("--timeout-seconds", type=int, default=900)
    agent_run.add_argument("--estimated-usd", type=float)
    agent_run.add_argument("--live", action="store_true")
    agent_run.add_argument(
        "--approval-id",
        help="Одноразовое APPROVED подтверждение paid_external_request",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    app = create_app(args.root)

    if args.command == "init":
        _print_json(
            {
                "status": "READY",
                "database": str(app.storage.database_path),
                "registered_roles": len(app.registry.list()),
                "paid_external_requests_enabled": app.budget.summary()[
                    "paid_external_requests_enabled"
                ],
            }
        )
    elif args.command == "roles":
        _print_json([asdict(role) for role in app.registry.list()])
    elif args.command == "doctor":
        version = sys.version_info
        _print_json(
            {
                "python": {
                    "running_version": sys.version.split()[0],
                    "expected_version": "3.14.6",
                    "compatible_major_minor": version[:2] == (3, 14),
                    "exact_version_match": version[:3] == (3, 14, 6),
                },
                "sqlite": sqlite3.sqlite_version,
                "codex_adapter": CodexAdapter(project_root=app.project_root).availability(),
                "budget_policy": app.budget.summary(),
                "database": str(app.storage.database_path),
                "network_used": False,
                "gdevelop_modified": False,
            }
        )
    elif args.command == "budget":
        _print_json(app.budget.summary())
    elif args.command == "dry-run":
        result = app.coordinator.run_demo_niche_research(
            game_title=args.game_title,
            brief=args.brief,
        )
        _print_json(asdict(result))
    elif args.command == "tasks":
        status = TaskStatus(args.status) if args.status else None
        _print_json([asdict(task) for task in app.tasks.list(status=status, limit=args.limit)])
    elif args.command == "task-show":
        _print_json(asdict(app.tasks.get(args.task_id)))
    elif args.command == "task-create":
        try:
            input_data = json.loads(args.input_json)
        except json.JSONDecodeError as exc:
            parser.error(f"Некорректный --input-json: {exc}")
        status = TaskStatus.READY if args.ready else TaskStatus.BACKLOG
        task = app.tasks.create(
            title=args.title,
            assigned_role=args.role,
            input_data=input_data,
            status=status,
            actor="owner",
        )
        _print_json(asdict(task))
    elif args.command == "approvals":
        _print_json(app.approvals.list(args.status))
    elif args.command == "approval-request":
        approval_id = app.approvals.request(
            action=args.action,
            description=args.description,
            requested_by="owner",
            task_id=args.task_id,
        )
        _print_json(app.approvals.get(approval_id))
    elif args.command == "approval-decide":
        _print_json(
            app.approvals.decide(
                args.approval_id,
                approved=args.approve,
                decided_by="owner",
                note=args.note,
            )
        )
    elif args.command == "audit":
        _print_json(app.audit.list(args.limit))
    elif args.command == "executions":
        _print_json([asdict(run) for run in app.executions.list(args.limit)])
    elif args.command == "executor-status":
        _print_json(app.executions.lock_status())
    elif args.command == "agent-run":
        try:
            input_data = json.loads(args.input_json)
        except json.JSONDecodeError as exc:
            parser.error(f"Некорректный --input-json: {exc}")
        if not isinstance(input_data, dict):
            parser.error("--input-json должен содержать JSON-объект")
        if args.brief:
            input_data["brief"] = args.brief
        try:
            result = app.coordinator.run_role_task(
                role_id=args.role,
                title=args.title,
                input_data=input_data,
                context_task_ids=tuple(args.context_task_id),
                live=args.live,
                approval_id=args.approval_id,
                estimated_usd=args.estimated_usd,
                timeout_seconds=args.timeout_seconds,
            )
        except (RuntimeError, ValueError, KeyError, PermissionError) as exc:
            _print_json({"status": "ERROR", "error": str(exc)})
            return 2
        _print_json(asdict(result))
    else:
        parser.error(f"Неизвестная команда: {args.command}")
    return 0

