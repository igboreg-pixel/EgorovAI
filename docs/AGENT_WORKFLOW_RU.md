# Workflow агентов

## Статусы

`BACKLOG`, `READY`, `IN_PROGRESS`, `WAITING_APPROVAL`, `BLOCKED`, `REVIEW`, `DONE`, `FAILED`.

Переходы проверяет `core/statuses.py`. Завершённая задача неизменяема; повтор после `FAILED` начинается через `READY`. Критическое действие переводит активную задачу в `WAITING_APPROVAL`, отказ — в `BLOCKED`.

## Контракт передачи

Передача включает: ID задачи и workflow, роль, исходный бриф, принятые входы, структурированный выход, допущения, источники/режим DEMO, открытые вопросы и критерий следующего этапа.

## Первый сценарий

```text
Coordinator
  -> Market Research
  -> Competitor Analyst
  -> Producer
  -> Game Designer
  -> Coordinator report
```

Каждая задача зависит от предыдущей. Workflow сохраняет результат в `tasks.output_json` и `memories`, затем выполняет `REVIEW -> DONE`. Итоговый отчёт появляется в `reports/`.

## Ошибки и восстановление

При исключении текущая и ещё не выполненные дочерние задачи получают `FAILED`, родитель и workflow — `FAILED`, причина попадает в аудит. Завершённые результаты сохраняются. Автоматического дорогостоящего повтора нет.

## Запуск без API

```powershell
py -3.14 -m core dry-run
```

Все выходы содержат `label=DEMO`, `demo=true` и предупреждение. `DemoProvider` сообщает стоимость `$0`; Budget Manager всё равно фиксирует операцию.

## Последовательный Codex Executor

`core/executor.py:AgentExecutor.run_role_task()` выбирает одну роль, загружает её инструкцию, принимает только завершённые context-задачи и создаёт dependency. По умолчанию создаётся `DRY_RUN`, который не запускает процесс.

LIVE выполняется только при одновременном наличии `--live`, положительного `--estimated-usd` и одноразового APPROVED owner-подтверждения `paid_external_request`, переданного как `--approval-id`. Budget Manager атомарно потребляет approval, создаёт резерв и выдаёт непрозрачный `PaidRequestPermit`. `CodexAdapter` потребляет permit перед subprocess и сам завершает учёт стоимости при успехе, ошибке или timeout. `executor_lock` разрешает ровно один LIVE run. Повторов после ошибки нет.

