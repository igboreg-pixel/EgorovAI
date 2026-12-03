# Egorov AI — отчёт о реализации реального AI-исполнителя

> Исторический отчёт задания №003. LIVE-команда с `--confirm-live` ниже отменена усилением задания №005. Использовать только одноразовый `--approval-id` и актуальный отчёт `reports/BUDGET_SECURITY_AUDIT_RU.md`.

Задание: №003  
Дата: 28.11.2026  
Рабочая папка: `D:\EgorovAI`

## Итог

Реализован один последовательный Codex Executor, который получает задачу от Coordinator, загружает инструкцию выбранной из 11 ролей, строит структурированный prompt и в LIVE-режиме готов запускать Codex CLI 0.172.0 командой `codex exec --json`.

По умолчанию работает `DRY_RUN`. LIVE закрыт тремя условиями: `--live`, точное подтверждение `--confirm-live LIVE_CODEX_EXEC` и положительный `--estimated-usd`, помещающийся во внутренний лимит `$3`.

Реальный `codex exec` в задании №003 **не запускался**. Подтверждены установленный CLI и версия 0.172.0; процесс исполнения и JSONL проверены автоматическими тестами с имитацией CLI. Поэтому реализация готова к первому контролируемому LIVE-запуску, но end-to-end результат настоящей модели пока не заявляется проверенным.

## Резервная копия и миграция

До миграции штатным SQLite backup API создана копия:

- файл: `backups/egorov_ai_20261128_181858_614323.db`;
- размер: 155648 байт;
- `PRAGMA integrity_check`: `ok`;
- схема: v1, 11 таблиц;
- исходная политика: paid requests выключены, лимит `$0`.

Предыдущие резервные копии и исходная база во время backup не изменялись. После backup выполнен `core init`:

- рабочая база мигрирована с v1 на v2;
- таблиц стало 13;
- добавлены `provider_runs` и `executor_lock`;
- сохранены прежние задачи, DEMO-результаты и бюджетный журнал;
- внутренний лимит установлен в `$3`;
- `paid_external_requests_enabled=true`;
- целостность рабочей базы после миграции: `ok`.

## Что реализовано

### Codex CLI adapter

`core/providers/codex_adapter.py`, класс `CodexAdapter`:

- `availability()` безопасно выполняет только `codex --version`;
- `verify()` требует точное совпадение с `0.172.0`;
- `build_command()` формирует список аргументов, а не shell-строку;
- `generate()` выполняет ровно один неинтерактивный запуск и не делает retry;
- команда использует `exec --json --sandbox read-only --skip-git-repo-check -`;
- prompt передаётся через stdin и не попадает в команду/history;
- `subprocess.run(..., shell=False)` получает фиксированный cwd проекта;
- timeout ограничен диапазоном 1–3600 секунд;
- JSONL разбирается в структурированный результат роли;
- сохраняются доступные usage, exit code и только явно reported `actual_cost_usd`/`total_cost_usd`;
- stderr и результаты проходят redaction;
- invalid JSON, non-zero exit и timeout завершают задачу ошибкой без повторного запроса.

### Ролевой prompt

`core/prompts.py`, `RolePromptBuilder.build()`:

- использует реальный текст `agents/roles/*.md`, а не только запись реестра;
- передаёт task ID, title, input и принятый context;
- требует единый JSON-контракт результата;
- запрещает изменение файлов, GDevelop, вложенные Codex-сессии и выдуманные данные;
- `digest()` сохраняет SHA-256 prompt вместо самого prompt.

### Последовательный исполнитель

`core/executor.py`, `AgentExecutor.run_role_task()`:

- поддерживает все 11 зарегистрированных ролей через `ROLE_PRIMARY_ACTION`;
- Coordinator выбирает ровно одну роль на запуск;
- принимает только `DONE` context-задачи;
- добавляет dependency между предыдущей и следующей задачей;
- загружает ролевую инструкцию только внутри project root;
- создаёт task, переходы статусов, output и memory;
- использует singleton `executor_lock`, запрещающий второй одновременный LIVE;
- DRY-RUN не запускает subprocess и оставляет задачу `READY`;
- LIVE проводит задачу через `IN_PROGRESS -> REVIEW -> DONE` либо `FAILED`;
- автоматических повторов нет.

`core/coordinator.py:Coordinator.run_role_task()` предоставляет Coordinator единую точку последовательной передачи.

### История исполнения

`core/executions.py`, класс `ExecutionHistory`:

- создаёт и завершает `provider_runs`;
- сохраняет mode/status, безопасную command, cwd, prompt hash, estimate, reported actual, cost status, usage, safe response/error и exit code;
- управляет singleton lock;
- читает историю после перезапуска.

Prompt, stdout JSONL целиком, environment и данные авторизации не сохраняются.

### Бюджет

`core/budget.py` и схема v2:

- внутренний проектный лимит — `$3`;
- положительный LIVE estimate резервируется до model call;
- committed + reserved учитываются отдельно;
- если Codex сообщает actual USD, резерв заменяется фактом;
- если actual USD отсутствует, estimate остаётся `RESERVED`, но не становится фактом;
- любая незакрытая платная резервация блокирует следующий LIVE, потому что достоверный остаток уже неизвестен;
- ошибка/timeout с неизвестной стоимостью также не освобождает резерв;
- actual выше внутреннего лимита всё равно честно записывается, после чего новые запуски блокируются.

Лимит `$3` — контроль Egorov AI, а не гарантированный hard limit биллинга OpenAI.

### Секреты

`core/security.py` добавляет `sanitize()` и `redact_text()` для key-shaped и строковых секретов. Санитизация применяется к task input/output, memory, audit, provider response и error. API-ключи в исходники и отчёты не добавлялись.

## Изменённые файлы

### Новые

- `core/security.py`;
- `core/prompts.py`;
- `core/executions.py`;
- `core/executor.py`;
- `tests/test_executor.py`;
- `docs/CODEX_EXECUTOR_RU.md`;
- `reports/EXECUTOR_IMPLEMENTATION_REPORT_RU.md`;
- `backups/egorov_ai_20261128_181858_614323.db`.

### Изменённые исходники

- `core/app.py`;
- `core/audit.py`;
- `core/budget.py`;
- `core/cli.py`;
- `core/coordinator.py`;
- `core/memory.py`;
- `core/models.py`;
- `core/storage.py`;
- `core/tasks.py`;
- `core/providers/__init__.py`;
- `core/providers/codex_adapter.py`;
- `tests/test_controls.py`.

### Изменённые инструкции и документация

- `README.md`;
- `agents/roles/01_COORDINATOR_RU.md`;
- `agents/roles/06_DEVELOPER_RU.md`;
- `docs/AGENT_WORKFLOW_RU.md`;
- `docs/API_BUDGET_POLICY_RU.md`;
- `docs/ARCHITECTURE_RU.md`;
- `docs/DATABASE_SCHEMA_RU.md`;
- `docs/ROADMAP_RU.md`.

### Локальные данные

- `data/egorov_ai.db` — миграция v2 и один успешный DRY-RUN history/task.

Существующие файлы и записи не удалялись. GDevelop, его проект и MCP не изменялись.

## Результаты проверок

### Автоматические тесты

Команда:

```powershell
& 'C:\Users\Игорь\AppData\Local\Programs\Python\Python314\python.exe' -m unittest discover -s tests -v
```

Результат: **21 тест, 21 OK**, 4.224 секунды.

Проверено:

- DRY-RUN не вызывает subprocess;
- exact version gate 0.172.0;
- безопасный command list, `shell=False`, project cwd и read-only sandbox;
- structured JSONL output и usage;
- reported actual cost и commit;
- последовательный handoff и dependency;
- покрытие основным действием всех 11 ролей;
- stop после неизвестной actual cost;
- stop при бюджетном лимите;
- ошибка без автоматического retry;
- сохранение failure/status/history;
- persistence после перезапуска;
- redaction secret-shaped input/output/error;
- прежние DEMO, tasks, approvals и registry tests.

### `core doctor`

Без `codex exec` подтверждено:

- Python: 3.14.6, exact match;
- SQLite: 3.50.4;
- Codex CLI найден;
- detected version: 0.172.0;
- version match: true;
- сеть не использовалась;
- GDevelop не изменялся.

### DRY-RUN Research Agent

Успешный результат:

- `run_id`: `7a25bea5-8277-4268-ba7c-477c32fc8c19`;
- `task_id`: `a32eb5cb-04fe-4e46-9c06-2e9d44a12158`;
- role: `market_research`;
- mode/status: `DRY_RUN`;
- sandbox: `read-only`;
- timeout: 900 секунд;
- estimate/actual: `NULL/NULL`;
- cost status: `NOT_APPLICABLE`;
- Codex subprocess: не запускался.

Первая попытка передать inline `--input-json` остановилась в argparse до создания задачи из-за Windows PowerShell quoting. API и Codex не вызывались. Для надёжного первого запуска добавлен отдельный `--brief`, не требующий JSON-экранирования.

### Состояние базы после проверок

- `PRAGMA integrity_check`: `ok`;
- schema versions: 1, 2;
- таблиц: 13;
- provider runs: 1 DRY-RUN;
- executor lock: свободен;
- budget committed: `$0`;
- budget reserved: `$0`.

## Что реально работает

- обнаружение и проверка версии установленного Codex CLI;
- безопасная подготовка реальной команды `codex exec --json`;
- загрузка инструкции любой из 11 ролей;
- DRY-RUN по умолчанию;
- явный LIVE gate;
- один последовательный executor;
- передача результата завершённой задачи следующей роли;
- статусы, output, memory, audit и execution history в SQLite;
- budget reservation/commit/unknown-cost stop;
- redaction секретов;
- error/timeout path без retry;
- восстановление истории после перезапуска.

## Оставшиеся ограничения

1. Настоящий `codex exec` намеренно не запускался, поэтому совместимость всех command flags и фактического JSONL именно установленной сборки будет окончательно подтверждена только первым LIVE.
2. Codex CLI может не сообщать фактическую USD-стоимость. В этом случае после первого LIVE следующие платные запуски будут заблокированы до ручной сверки/решения владельца.
3. Внутренний `$3` не управляет биллингом OpenAI и не гарантирует внешний hard cap.
4. Estimate задаёт владелец/оператор; Core проверяет число и оставшийся внутренний лимит, но не может доказать тариф до запроса.
5. DRY-RUN создаёт новую задачу `READY`; повторное продолжение именно этой preview-задачи отдельной CLI-командой пока не реализовано.
6. После аварийного завершения всего процесса singleton lock может потребовать ручной диагностики; автоматический stale-lock reset намеренно отсутствует.
7. Реальный market data collector, GDevelop, game QA и HTML5 build не входят в задание №003.
8. Git-репозиторий по результатам прежнего аудита всё ещё не имеет baseline commit.

## Расходы API

Платных обращений выполнено: **0**.  
`codex exec` выполнено: **0**.  
Фактические расходы: **$0.00**.  
Зарезервировано после задания: **$0.00**.  
Внутренний доступный лимит: **$3.00**.

## Следующая одна команда — первый реальный Research Agent

Запускать только когда владелец готов выполнить первый LIVE и принять возможную блокировку следующих запусков при отсутствии reported actual cost:

```powershell
& 'C:\Users\Игорь\AppData\Local\Programs\Python\Python314\python.exe' -m core agent-run --role market_research --title "LIVE: первый Research Agent" --brief "Проанализируй только локальные материалы Egorov AI и подготовь проверяемый план реального исследования рынка; не выдумывай источники и не изменяй файлы" --live --confirm-live LIVE_CODEX_EXEC --estimated-usd 0.25
```

`$0.25` в этой команде — предварительный внутренний резерв, а не фактическая стоимость и не гарантия тарифа OpenAI.
