from typing import Any

import pytest
from loguru import logger


class ClosedPauses:
    """The fields of each `Pause closed` DEBUG line written while a test runs."""

    def __init__(self):
        self.lines: list[dict[str, str]] = []

    def collect(self, message: Any):
        """Stores the k=v fields of one `Pause closed` line."""
        text: str = message.record["message"]
        if text.startswith("Pause closed: "):
            fields = text.removeprefix("Pause closed: ").split()
            self.lines.append(dict(field.split("=", 1) for field in fields))


@pytest.fixture
def closed_pauses():
    """Collects the `Pause closed` lines written during the test."""
    pauses = ClosedPauses()
    sink = logger.add(pauses.collect, level="DEBUG")
    yield pauses
    logger.remove(sink)
