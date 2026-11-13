from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from tools.turn_trace import TurnTrace

SAY_WIDTH = 32
COLUMNS = (
    "turn",
    "say",
    "commit",
    "submit",
    "floor",
    "first",
    "stream",
    "total",
    "slowest",
    "bridge",
)


class DialogueReport(BaseModel):
    """The event log of one dialogue run: every turn with its stages, plus the run totals.

    `model_calls` and `model_roles` count the finished SDK runs since the harness started.
    """

    data_dir: str
    started_ts: float
    finished_ts: float
    model_calls: int
    model_roles: dict[str, int]
    turns: list[TurnTrace]

    @classmethod
    def read(cls, path: Path) -> "DialogueReport":
        """Reads the event log written by `write`."""
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def write(self, path: Path) -> None:
        """Writes the event log as one JSON document."""
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    def render(self) -> str:
        """Returns the per-turn table, the run totals and the bridge and answer lines."""
        rows = [COLUMNS, *(self._row(turn) for turn in self.turns)]
        widths = [max(len(row[i]) for row in rows) for i in range(len(COLUMNS))]
        lines = [
            "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True))
            for row in rows
        ]
        lines.append("")
        lines.append(
            f"{len(self.turns)} turns in {self.finished_ts - self.started_ts:.1f} s, "
            f"{self.model_calls} model calls: {self._roles()}"
        )
        lines.extend(self._details())
        return "\n".join(lines)

    def _row(self, turn: TurnTrace) -> tuple[str, ...]:
        timings = turn.timings
        return (
            str(turn.index + 1),
            turn.say[:SAY_WIDTH],
            _clock(turn.commit_ts),
            _ms(timings.submit_ms),
            _ms(timings.floor_ms),
            _ms(timings.first_ms),
            _ms(timings.stream_ms),
            _ms(timings.total_ms),
            timings.slowest or "-",
            turn.bridge_source or "-",
        )

    def _roles(self) -> str:
        return ", ".join(f"{role} {count}" for role, count in sorted(self.model_roles.items()))

    def _details(self) -> list[str]:
        lines = []
        for turn in self.turns:
            lines.append(
                f"  {turn.index + 1}  bridge {turn.bridge_source or '-'}: "
                f"{_quote(turn.bridge_text)}"
            )
            lines.append(f"     first answer: {_quote(turn.first_answer_text)}")
            lines.append(f"     answer end: {_clock(turn.answer_end_ts)}")
            states = ", ".join(
                f"{transition.previous or '?'}->{transition.state}"
                for transition in turn.state_transitions
            )
            lines.append(f"     states: {states or '-'}")
        return lines


def _ms(value: float | None) -> str:
    return "-" if value is None else f"{max(0.0, value):.0f}ms"


def _clock(ts: float | None) -> str:
    return "-" if ts is None else datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]


def _quote(text: str | None) -> str:
    return "-" if text is None else repr(text)
