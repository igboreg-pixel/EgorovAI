from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from core.app import EgorovApp, create_app


class TemporaryProject:
    def __init__(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        source_agents = Path(__file__).resolve().parents[1] / "agents"
        shutil.copytree(source_agents, self.root / "agents")
        (self.root / "data").mkdir()
        (self.root / "reports").mkdir()

    def app(self) -> EgorovApp:
        return create_app(self.root)

    def cleanup(self) -> None:
        self._temporary.cleanup()

