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
FIELD = re.compile(r"(\w+)=('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|\S+)")
SINKS = ("debug", "jarvis")


class LogReader:
    """Parses the loguru lines of the log folder into typed events with wall-clock timestamps."""

    def read(self, path: Path) -> list[LogEvent]:
        """Returns every event of the log file at `path`, in file order."""
        events = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = LINE.match(line)
            if match is not None:
                events.append(_event(match))
        return events

    def read_run(self, logs: Path) -> list[LogEvent]:
        """Returns the events of the newest run in the log folder `logs`, in file order.

        The sink whose live file was written last is read: `debug.log` with its rotated files
        when it holds the newer run, else `jarvis.log` with its rotated files. Files are read
        newest first until one holds a `Jarvis starting` line, and the events from that run's
        starting line on are returned.
        """
        stem = max(SINKS, key=lambda name: _modified(logs / f"{name}.log"))
        files = sorted(logs.glob(f"{stem}.*.log")) + [logs / f"{stem}.log"]
        events: list[LogEvent] = []
        for path in reversed(files):
            if not path.exists():
                continue
            block = self.read(path)
            events = block + events
            if any(event.kind == "starting" for event in block):
                break
        starts = [index for index, event in enumerate(events) if event.kind == "starting"]
        return events[starts[-1] :] if starts else events


def _modified(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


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
        fields=_fields(message),
    )


def _kind(message: str) -> Kind:
    if TRANSITION.match(message) is not None:
        return "transition"
    if message.startswith("Event: "):
        return "event"
    if message.startswith("Floor line "):
        return "floor"
    if message.startswith("Aside released at "):
        return "aside"
    if message.startswith("Mind answers at "):
        return "mind_answer"
    if message.startswith("Jarvis starting:"):
        return "starting"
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


def _fields(message: str) -> dict[str, str]:
    return {name: value for name, value in FIELD.findall(message)}
