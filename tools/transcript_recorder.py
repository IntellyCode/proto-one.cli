import re
import threading
from pathlib import Path

from tools.transcript_line import TranscriptLine

ANSI = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[()][A-Za-z0-9]|[=>])"
)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SPEECH = "Jarvis: "


class TranscriptRecorder:
    """The terminal output split into lines, each stamped with the clock at its arrival.

    `feed` takes raw terminal bytes, removes escape sequences and appends every complete line.
    `t` is monotonic and absolute; `ts` is the wall clock at the read. `write` emits each line as
    its monotonic seconds from `base`, a tab and the text.
    """

    def __init__(self, base: float) -> None:
        self._base = base
        self._lock = threading.Lock()
        self._lines: list[TranscriptLine] = []
        self._pending = ""
        self._pending_stamp = TranscriptLine(t=0.0, ts=0.0, text="")

    def feed(self, data: bytes, mono: float, wall: float) -> None:
        """Adds the terminal bytes `data` read at `mono` on the monotonic clock."""
        text = ANSI.sub("", data.decode("utf-8", errors="replace"))
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = CONTROL.sub("", text)
        with self._lock:
            self._pending += text
            *complete, self._pending = self._pending.split("\n")
            self._lines.extend(
                TranscriptLine(t=mono, ts=wall, text=line.rstrip()) for line in complete
            )
            self._pending_stamp = TranscriptLine(t=mono, ts=wall, text=self._pending)

    @property
    def lines(self) -> list[TranscriptLine]:
        """The complete lines recorded so far."""
        with self._lock:
            return list(self._lines)

    def text(self) -> str:
        """All recorded output, including an unfinished final line."""
        with self._lock:
            lines = [line.text for line in self._lines]
            if self._pending:
                lines.append(self._pending)
            return "\n".join(lines)

    def contains(self, marker: str) -> bool:
        """Whether the recorded output holds `marker` anywhere."""
        with self._lock:
            return marker in self._pending or any(marker in line.text for line in self._lines)

    def has_prompt(self) -> bool:
        """Whether the line interface has drawn its `>` prompt."""
        with self._lock:
            if self._pending.strip() == ">":
                return True
            return any(line.text.strip() == ">" for line in self._lines)

    def speech_between(self, start: float, end: float) -> list[TranscriptLine]:
        """The spoken lines whose arrival time lies in `[start, end)`."""
        return [
            line for line in self.lines if start <= line.t < end and SPEECH in line.text
        ]

    def write(self, path: Path) -> None:
        r"""Writes every line as `<seconds>\t<text>`, seconds measured from `base`."""
        with self._lock:
            lines = list(self._lines)
            if self._pending:
                lines.append(self._pending_stamp)
            path.write_text(
                "".join(f"{line.t - self._base:9.3f}\t{line.text}\n" for line in lines),
                encoding="utf-8",
            )
