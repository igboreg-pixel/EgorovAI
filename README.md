# Egorov AI

Локальный проверяемый фундамент мультиагентной AI-студии. На первом этапе одна
локальная программа последовательно применяет инструкции 11 ролей; отдельные
постоянные платные процессы для каждой роли не запускаются.

## Быстрый старт

Требуется Python 3.14.x. В проекте нет сторонних Python-зависимостей.

```powershell
cd D:\EgorovAI
py -3.14 -m core init
py -3.14 -m core roles
py -3.14 -m core dry-run
py -3.14 -m core agent-run --role market_research --title "Preview" --brief "Проверить executor"
py -3.14 -m unittest discover -s tests -v
```

`dry-run` не обращается к сети и помечает все результаты `DEMO`. Рабочая база
создаётся в `data\egorov_ai.db`, отчёт — в `reports\`.

Документация начинается с [docs/PRODUCT_STRATEGY_RU.md](docs/PRODUCT_STRATEGY_RU.md)
и [docs/ARCHITECTURE_RU.md](docs/ARCHITECTURE_RU.md).

## Codex executor

`agent-run` по умолчанию выполняет только `DRY_RUN`: создаёт задачу и запись
истории, но не запускает Codex. LIVE требует `--live`, положительную
`--estimated-usd` и одноразовый `--approval-id`: APPROVED owner-подтверждение
`paid_external_request`. Budget Manager атомарно резервирует сумму и выдаёт
непрозрачный permit, который Codex Adapter обязан однократно потребить перед
`codex exec --json`. Используется read-only sandbox; автоматических повторов нет.

## Текущие ограничения

- Реальный `codex exec` в задании №003 не запускался; проверены версия CLI и
  имитационный executor.
- Codex CLI может не сообщать USD-стоимость отдельного запуска. В этом случае
  estimate остаётся зарезервированным и не записывается как actual cost.
- DeskPilot не найден, его путь и API не предполагаются.
- GDevelop-проект не читается и не изменяется.
- Исследование рынка в этом этапе — демонстрационная гипотеза, а не актуальные
  рыночные данные.

