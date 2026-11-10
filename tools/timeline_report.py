import re

from tools.log_event import LogEvent
from tools.stored_turn import StoredTurn

LOGGED = (
    ("committed", re.compile(r"^Committed turn ")),
    ("draft_short", re.compile(r"^Line draft from .* falls short of ")),
    ("draft_ready", re.compile(r"^Line draft from .*: ")),
    ("opening", re.compile(r"^Voice opening")),
    ("aside", re.compile(r"^(Voice aside|Voice wait request|First thinking excerpt)")),
    ("answer_gate", re.compile(r"^(Mind answers at |Floor line |Aside released at )")),
    ("answer_unsaid", re.compile(r"^Voice (leaves the answer|could not speak)")),
    ("clause", re.compile(r"^Clause .* (started|ended)$")),
    ("cut", re.compile(r"^(Playback cut|Barge-in|Resumed within|False commit)")),
)
LABEL_WIDTH = 16


class TimelineReport:
    """The voice path of one run as a single time-ordered table.

    The rows come from the recorder and from the app log lines that name the same moments:
    commits, drafts, openings, asides, answer gates and clauses. Times read in seconds from
    `t0`. `render()` returns the table, one line per row, then the commit summary with each
    commit's first-sound latency and opening source, then the stored turns.
    """

    def __init__(
        self,
        rows: list[tuple[float, str, str]],
        log: list[LogEvent],
        turns: list[StoredTurn],
        t0: float,
    ):
        merged = list(rows)
        for event in log:
            if event.ts >= t0:
                kind = _logged_kind(event.message)
                if kind is not None:
                    merged.append((event.ts, kind, event.message))
        self._rows = sorted(merged, key=lambda row: row[0])
        self._turns = [turn for turn in turns if turn.created_ts >= t0]
        self._t0 = t0

    def commits(self) -> list[tuple[float, float | None, str]]:
        """Returns `(commit_ts, first_sound_latency_s, opening_source)` for each commit."""
        starts = [row[0] for row in self._rows if row[1] == "committed"]
        found = []
        for index, start in enumerate(starts):
            end = starts[index + 1] if index + 1 < len(starts) else float("inf")
            span = [row for row in self._rows if start <= row[0] < end]
            sound = next((r[0] for r in span if r[1] == "playback" and r[2] == "playing"), None)
            opening = next((r[2] for r in span if r[1] == "opening"), "")
            source = next((s for s in ("draft", "fresh") if f"({s})" in opening), "none")
            found.append((start, None if sound is None else sound - start, source))
        return found

    def render(self) -> str:
        """Returns the timeline, the commit summary and the stored turns as text."""
        lines = ["TIMELINE (seconds from the first microphone block)"]
        for ts, kind, detail in self._rows:
            lines.append(f"{ts - self._t0:8.2f}  {kind:<{LABEL_WIDTH}} {detail}")
        lines.append("")
        lines.append("COMMITS")
        for ts, latency, source in self.commits():
            sound = "no sound" if latency is None else f"first sound {latency:.2f} s after commit"
            lines.append(f"{ts - self._t0:8.2f}  opening={source:<6} {sound}")
        lines.append("")
        lines.append("TURN LOG")
        for turn in self._turns:
            latency = turn.latency_to_first_audio_ms
            tail = "" if latency is None else f"  [first audio {latency:.0f} ms]"
            at = turn.created_ts - self._t0
            lines.append(f"{at:8.2f}  {turn.speaker:<9} {turn.text!r}{tail}")
        return "\n".join(lines)


def _logged_kind(message: str) -> str | None:
    for kind, pattern in LOGGED:
        if pattern.match(message):
            return kind
    return None
