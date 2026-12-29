import json
import os
from pathlib import Path

from jarvis.contracts import AgentRecord


class AgentStore:
    """The agents' records in one JSON file, `agents.json`.

    `save` replaces the file atomically with every record; `load` returns the records in file
    order, an empty list while the file is absent.
    """

    def __init__(self, path: Path):
        self._path = path

    def load(self) -> list[AgentRecord]:
        """Returns the stored records."""
        if not self._path.is_file():
            return []
        return [
            AgentRecord.model_validate(raw)
            for raw in json.loads(self._path.read_text(encoding="utf-8"))
        ]

    def save(self, records: list[AgentRecord]) -> None:
        """Replaces the file with `records`."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        temp.write_text(
            json.dumps([record.model_dump(mode="json") for record in records]), encoding="utf-8"
        )
        os.replace(temp, self._path)
