from __future__ import annotations


class DeskPilotUnavailable(RuntimeError):
    pass


class DeskPilotAdapter:
    """Explicit placeholder. No path, protocol, or executable is assumed."""

    available = False

    def status(self) -> dict[str, object]:
        return {
            "available": False,
            "configured": False,
            "path": None,
            "reason": "DeskPilot не найден; интеграция не настроена.",
        }

    def execute(self, *_args: object, **_kwargs: object) -> None:
        raise DeskPilotUnavailable("DeskPilot не найден; выполнение запрещено")

