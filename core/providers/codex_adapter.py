from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..budget import InvalidPaidRequestPermit, PaidRequestPermit
from ..models import ProviderRequest, ProviderResponse
from ..prompts import RolePromptBuilder
from ..security import redact_text, sanitize
from .base import ProviderAdapter, ProviderDisabledError


_VERSION_PATTERN = re.compile(r"\b(\d+\.\d+\.\d+)\b")
_ACTUAL_COST_KEYS = frozenset({"actual_cost_usd", "total_cost_usd"})
_PAID_EXECUTION_GATE = object()


class CodexExecutionError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status: str = "FAILED",
        exit_code: int | None = None,
        usage: dict[str, Any] | None = None,
        actual_cost_usd: float | None = None,
        cost_source: str | None = None,
        cost_status: str | None = None,
    ):
        super().__init__(redact_text(message))
        self.status = status
        self.exit_code = exit_code
        self.usage = usage or {}
        self.actual_cost_usd = actual_cost_usd
        self.cost_source = cost_source
        self.cost_status = cost_status


ProcessRunner = Callable[..., subprocess.CompletedProcess[str]]


class CodexAdapter(ProviderAdapter):
    """Safe non-interactive Codex CLI executor.

    The prompt is delivered through stdin and is never included in the command
    or execution-history record. LIVE execution is fail-closed and requires an
    exact confirmation token supplied by the caller.
    """

    name = "codex-cli"
    expected_version = "0.172.0"

    def __init__(
        self,
        *,
        project_root: Path,
        executable: str | None = None,
        timeout_seconds: int = 900,
        runner: ProcessRunner | None = None,
        prompt_builder: RolePromptBuilder | None = None,
    ):
        root = project_root.resolve()
        if not root.is_dir():
            raise ValueError(f"Рабочий каталог Codex не существует: {root}")
        if timeout_seconds < 1 or timeout_seconds > 3600:
            raise ValueError("Timeout Codex должен быть от 1 до 3600 секунд")
        self.project_root = root
        self._explicit_executable = executable
        self.timeout_seconds = timeout_seconds
        self.runner = runner or subprocess.run
        self.prompt_builder = prompt_builder or RolePromptBuilder()
        self._verified_executable: str | None = None

    def _resolve_executable(self) -> str | None:
        if self._explicit_executable:
            return self._explicit_executable
        for candidate in ("codex.exe", "codex.cmd", "codex"):
            resolved = shutil.which(candidate)
            if resolved:
                return resolved
        return None

    def availability(self) -> dict[str, Any]:
        executable = self._resolve_executable()
        result: dict[str, Any] = {
            "available_on_path": executable is not None,
            "executable": executable,
            "expected_version": self.expected_version,
            "detected_version": None,
            "version_matches": False,
            "dry_run_default": True,
            "live_requires_budget_permit": True,
        }
        if executable is None:
            result["note"] = "Codex CLI не найден; LIVE-выполнение заблокировано."
            return result
        try:
            completed = self._run_process(
                (executable, "--version"),
                input_text=None,
                timeout_seconds=min(self.timeout_seconds, 10),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            result["note"] = f"Не удалось проверить версию Codex CLI: {redact_text(str(exc))}"
            return result
        version_text = f"{completed.stdout}\n{completed.stderr}"
        match = _VERSION_PATTERN.search(version_text)
        detected = match.group(1) if match else None
        result["detected_version"] = detected
        result["version_matches"] = completed.returncode == 0 and detected == self.expected_version
        result["note"] = (
            "Версия подтверждена; LIVE остаётся выключен без явных флагов конкретного запуска."
            if result["version_matches"]
            else "Версия отсутствует или не совпадает; LIVE-выполнение заблокировано."
        )
        return result

    def verify(self) -> str:
        status = self.availability()
        if not status["available_on_path"]:
            raise ProviderDisabledError("Codex CLI не найден")
        if not status["version_matches"]:
            raise ProviderDisabledError(
                f"Требуется Codex CLI {self.expected_version}, обнаружено: "
                f"{status['detected_version'] or 'неизвестно'}"
            )
        self._verified_executable = str(status["executable"])
        return self._verified_executable

    def build_command(self, _request: ProviderRequest) -> tuple[str, ...]:
        executable = self._verified_executable or self._resolve_executable() or "codex"
        return (
            executable,
            "exec",
            "--json",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "-",
        )

    def preview(self, request: ProviderRequest) -> dict[str, Any]:
        prompt = self.prompt_builder.build(request)
        return {
            "command": self.build_command(request),
            "working_directory": str(self.project_root),
            "prompt_sha256": self.prompt_builder.digest(prompt),
            "timeout_seconds": self.timeout_seconds,
            "sandbox": "read-only",
        }

    def generate(
        self,
        request: ProviderRequest,
        permit: PaidRequestPermit | None = None,
    ) -> ProviderResponse:
        if not isinstance(permit, PaidRequestPermit):
            raise InvalidPaidRequestPermit(
                "CodexAdapter требует одноразовый PaidRequestPermit от Budget Manager"
            )
        if self._verified_executable is None:
            self.verify()

        prompt = self.prompt_builder.build(request)
        command = self.build_command(request)
        permit.consume(provider=self.name, task_id=request.task_id)
        try:
            completed = self._run_process(
                command,
                input_text=prompt,
                timeout_seconds=self.timeout_seconds,
                execution_gate=_PAID_EXECUTION_GATE,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = self._coerce_output(exc.stdout)
            events, _invalid_count = self._parse_events(stdout)
            usage = self._extract_usage(events)
            actual_cost, cost_source = self._extract_actual_cost(events)
            cost_status = permit.settle(
                actual_usd=actual_cost,
                cost_source=cost_source,
                outcome="TIMED_OUT",
            )
            raise CodexExecutionError(
                f"Codex CLI превысил timeout {self.timeout_seconds} секунд",
                status="TIMED_OUT",
                usage=usage,
                actual_cost_usd=actual_cost,
                cost_source=cost_source,
                cost_status=cost_status,
            ) from exc
        except OSError as exc:
            cost_status = permit.settle(
                actual_usd=None,
                cost_source=None,
                outcome="PROCESS_START_FAILED",
            )
            raise CodexExecutionError(
                f"Codex CLI не запущен: {exc}", cost_status=cost_status
            ) from exc
        except Exception as exc:
            cost_status = permit.settle(
                actual_usd=None,
                cost_source=None,
                outcome="EXECUTOR_EXCEPTION",
            )
            raise CodexExecutionError(
                f"Ошибка запуска Codex CLI: {exc}", cost_status=cost_status
            ) from exc

        events, invalid_count = self._parse_events(completed.stdout)
        usage = self._extract_usage(events)
        actual_cost, cost_source = self._extract_actual_cost(events)
        if completed.returncode != 0:
            safe_stderr = redact_text(completed.stderr or "")[:1000]
            cost_status = permit.settle(
                actual_usd=actual_cost,
                cost_source=cost_source,
                outcome="FAILED",
            )
            raise CodexExecutionError(
                f"Codex CLI завершился с кодом {completed.returncode}: {safe_stderr}",
                exit_code=completed.returncode,
                usage=usage,
                actual_cost_usd=actual_cost,
                cost_source=cost_source,
                cost_status=cost_status,
            )

        message = self._extract_final_message(events)
        if not message:
            cost_status = permit.settle(
                actual_usd=actual_cost,
                cost_source=cost_source,
                outcome="MISSING_FINAL_MESSAGE",
            )
            raise CodexExecutionError(
                "Codex CLI не вернул итоговое сообщение",
                exit_code=completed.returncode,
                usage=usage,
                actual_cost_usd=actual_cost,
                cost_source=cost_source,
                cost_status=cost_status,
            )
        try:
            content = self._parse_structured_content(message, request)
        except CodexExecutionError as exc:
            exc.actual_cost_usd = actual_cost
            exc.cost_source = cost_source
            exc.cost_status = permit.settle(
                actual_usd=actual_cost,
                cost_source=cost_source,
                outcome="INVALID_RESPONSE",
            )
            raise
        cost_status = permit.settle(
            actual_usd=actual_cost,
            cost_source=cost_source,
            outcome="SUCCEEDED",
        )
        return ProviderResponse(
            provider=self.name,
            content=sanitize(content),
            estimated_cost_usd=0.0,
            actual_cost_usd=actual_cost,
            is_demo=False,
            metadata={
                "usage": sanitize(usage),
                "cost_source": cost_source,
                "cost_available": actual_cost is not None,
                "cost_status": cost_status,
                "event_count": len(events),
                "invalid_json_line_count": invalid_count,
                "exit_code": completed.returncode,
                "prompt_sha256": self.prompt_builder.digest(prompt),
            },
        )

    def _run_process(
        self,
        command: tuple[str, ...],
        *,
        input_text: str | None,
        timeout_seconds: int,
        execution_gate: object | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if len(command) > 1 and command[1] == "exec" and execution_gate is not _PAID_EXECUTION_GATE:
            raise InvalidPaidRequestPermit(
                "Низкоуровневый codex exec разрешён только после потребления PaidRequestPermit"
            )
        kwargs: dict[str, Any] = {
            "cwd": str(self.project_root),
            "input": input_text,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout_seconds,
            "shell": False,
            "check": False,
            "env": os.environ.copy(),
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        return self.runner(list(command), **kwargs)

    @staticmethod
    def _coerce_output(value: str | bytes | None) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        return value

    @staticmethod
    def _parse_events(stdout: str) -> tuple[list[dict[str, Any]], int]:
        events: list[dict[str, Any]] = []
        invalid_count = 0
        for line in stdout.splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                invalid_count += 1
                continue
            if isinstance(event, dict):
                events.append(event)
            else:
                invalid_count += 1
        return events, invalid_count

    @staticmethod
    def _extract_final_message(events: list[dict[str, Any]]) -> str | None:
        for event in reversed(events):
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                for key in ("text", "content", "message"):
                    if isinstance(item.get(key), str):
                        return item[key]
            if event.get("type") in {"agent_message", "message.completed"}:
                for key in ("text", "content", "message"):
                    if isinstance(event.get(key), str):
                        return event[key]
        return None

    @staticmethod
    def _extract_usage(events: list[dict[str, Any]]) -> dict[str, Any]:
        for event in reversed(events):
            usage = event.get("usage")
            if isinstance(usage, dict):
                return sanitize(usage)
            response = event.get("response")
            if isinstance(response, dict) and isinstance(response.get("usage"), dict):
                return sanitize(response["usage"])
        return {}

    @classmethod
    def _extract_actual_cost(
        cls, events: list[dict[str, Any]]
    ) -> tuple[float | None, str | None]:
        for event_index in range(len(events) - 1, -1, -1):
            found = cls._find_cost(events[event_index])
            if found is not None:
                value, key_path = found
                return value, f"json_event[{event_index}].{key_path}"
        return None, None

    @classmethod
    def _find_cost(cls, value: Any, path: str = "") -> tuple[float, str] | None:
        if isinstance(value, dict):
            for key, item in value.items():
                current_path = f"{path}.{key}" if path else str(key)
                if key.casefold() in _ACTUAL_COST_KEYS and isinstance(item, (int, float)):
                    amount = float(item)
                    if math.isfinite(amount) and amount >= 0:
                        return amount, current_path
                nested = cls._find_cost(item, current_path)
                if nested is not None:
                    return nested
        elif isinstance(value, list):
            for index, item in enumerate(value):
                nested = cls._find_cost(item, f"{path}[{index}]")
                if nested is not None:
                    return nested
        return None

    @staticmethod
    def _parse_structured_content(message: str, request: ProviderRequest) -> dict[str, Any]:
        candidate = message.strip()
        if candidate.startswith("```") and candidate.endswith("```"):
            lines = candidate.splitlines()
            candidate = "\n".join(lines[1:-1]).strip()
        try:
            content = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise CodexExecutionError("Итог Codex не является допустимым JSON-объектом") from exc
        if not isinstance(content, dict):
            raise CodexExecutionError("Итог Codex должен быть JSON-объектом")
        content["role_id"] = request.role_id
        content["task_id"] = request.task_id
        if not isinstance(content.get("summary"), str):
            raise CodexExecutionError("В итоге Codex отсутствует строка summary")
        if not isinstance(content.get("handoff"), str):
            raise CodexExecutionError("В итоге Codex отсутствует строка handoff")
        for field in ("findings", "deliverables", "assumptions", "open_questions", "evidence"):
            if not isinstance(content.get(field), list):
                raise CodexExecutionError(f"В итоге Codex отсутствует массив {field}")
        return content
