# Codex Executor Egorov AI

## Назначение

Один локальный исполнитель последовательно применяет инструкции 11 ролей через Codex CLI 0.172.0. Он не создаёт 11 постоянных процессов и не подключает GDevelop/MCP.

## DRY-RUN по умолчанию

```powershell
py -3.14 -m core agent-run --role market_research --title "Preview" --brief "Проверить задачу"
```

DRY-RUN создаёт task и `provider_runs`, сохраняет хэш prompt, безопасную команду, cwd и timeout. Prompt и секреты в history не сохраняются. Codex CLI не запускается, задача остаётся `READY`.

## LIVE gate

LIVE требует три независимых условия:

1. `--live`;
2. одноразовый `--approval-id` для APPROVED owner-подтверждения `paid_external_request`;
3. конечный положительный `--estimated-usd`, который помещается в оставшийся внутренний лимит `$3`.

Budget Manager атомарно потребляет approval, создаёт резерв и выдаёт непрозрачный одноразовый permit. `CodexAdapter.generate()` без permit и низкоуровневый `_run_process()` с `exec` без внутреннего gate блокируются. Процесс запускается без `shell=True`, в корне проекта, с timeout, `--json`, `--sandbox read-only`, prompt через stdin и без автоматических повторов. До model call проверяется точная версия `0.172.0`.

Owner approval создаётся отдельно и используется один раз:

```powershell
py -3.14 -m core approval-request --action paid_external_request --description "Один Research LIVE"
py -3.14 -m core approval-decide <APPROVAL_ID> --approve
py -3.14 -m core agent-run --role market_research --title "Research LIVE" --brief "Краткое задание" --live --approval-id <APPROVAL_ID> --estimated-usd 0.25
```

Строковый ID только указывает запись: без APPROVED owner-решения и `consumed_at IS NULL` он не даёт полномочий.

## История и стоимость

`provider_runs` хранит mode/status, команду без prompt, SHA-256 prompt, estimate, reported actual, usage, safe response/error и exit code. `budget_ledger` хранит reservation/commit, approval ID, только SHA-256 permit и время его потребления. Raw permit не сохраняется.

Codex CLI может не вернуть USD-стоимость отдельного запуска. Тогда `actual_usd` остаётся `NULL`, `cost_status=ESTIMATED_ONLY`, а резерв не освобождается. Любая такая незакрытая платная резервация блокирует следующий LIVE-запуск, поскольку достоверный остаток внутреннего лимита неизвестен. Estimate никогда не записывается как фактический расход.

Внутренний `$3` — контроль приложения, а не гарантированный лимит OpenAI.

## Последовательная передача

Повторяемый `--context-task-id <DONE_TASK_ID>` добавляет dependency и передаёт принятую output-задачу следующей роли. Незавершённый контекст блокирует старт. Singleton `executor_lock` запрещает второй одновременный LIVE run.

## Диагностика

```powershell
py -3.14 -m core doctor
py -3.14 -m core budget
py -3.14 -m core executor-status
py -3.14 -m core executions --limit 20
```

`doctor` вызывает только `codex --version`, не `codex exec`.
