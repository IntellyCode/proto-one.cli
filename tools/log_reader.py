import ast
import re
from datetime import datetime
from pathlib import Path

from tools.log_event import Kind, LogEvent

LINE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*(?P<level>\w+)\s*\|\s*"
    r"(?P<where>.*?) - (?P<message>.*)$"
)
FLOOR = re.compile(r"^Floor line ([0-9.]+) s after the commit: (.*)$")
TRANSITION = re.compile(r"^Turn state (\w+) -> (\w+)$")


class LogReader:
    """Parses the loguru lines of `jarvis.log` into typed events with wall-clock timestamps."""

    def read(self, path: Path) -> list[LogEvent]:
        """Returns every event of the log at `path`, in file order."""
        events = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = LINE.match(line)
            if match is not None:
                events.append(_event(match))
        return events


def _event(match: re.Match[str]) -> LogEvent:
    ts = datetime.strptime(match["ts"], "%Y-%m-%d %H:%M:%S.%f").timestamp()
    message = match["message"]
    kind = _kind(message)
    return LogEvent(
        ts=ts,
        level=match["level"].strip(),
        kind=kind,
        message=message,
        value=_value(kind, message),
        previous=_previous(kind, message),
        elapsed_s=_elapsed(kind, message),
    )


def _kind(message: str) -> Kind:
    if TRANSITION.match(message) is not None:
        return "transition"
    if message.startswith("Floor line "):
        return "floor"
    if message.startswith("Aside released at "):
        return "aside"
    if message.startswith("Mind answers at "):
        return "mind_answer"
    if message.startswith("Jarvis started in "):
        return "started"
    if message.startswith("Jarvis stopped"):
        return "stopped"
    return "other"


def _value(kind: Kind, message: str) -> str | None:
    if kind == "transition":
        match = TRANSITION.match(message)
        return None if match is None else match[2]
    if kind == "floor":
        match = FLOOR.match(message)
        if match is None:
            return None
        value = ast.literal_eval(match[2])
        return value if isinstance(value, str) else None
    return None


def _previous(kind: Kind, message: str) -> str | None:
    if kind != "transition":
        return None
    match = TRANSITION.match(message)
    return None if match is None else match[1]


def _elapsed(kind: Kind, message: str) -> float | None:
    if kind != "floor":
        return None
    match = FLOOR.match(message)
    return None if match is None else float(match[1])
