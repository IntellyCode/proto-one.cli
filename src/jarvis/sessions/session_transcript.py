import json
import re
from pathlib import Path

from pydantic import ValidationError

from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.jarvis_turn import JarvisTurn
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_messenger import PEER_LABEL
from jarvis.sessions.transcript_line import TranscriptLine

_READ_TYPES = {"user", "assistant", "system", "attachment"}
_FIRST_BLOCK = 1 << 16


class SessionTranscript:
    """Reads a session's JSONL transcript under the Claude Code projects folder."""

    def __init__(self, projects_dir: Path) -> None:
        self._dir = projects_dir

    def path(self, session: ClaudeSession) -> Path:
        """The transcript file: the cwd with every non-alphanumeric character as `-`."""
        folder = re.sub(r"[^A-Za-z0-9]", "-", session.cwd)
        return self._dir / folder / f"{session.session_id}.jsonl"

    def final_report(self, session: ClaudeSession) -> str:
        """The text of the last turn.

        Reads the file's tail in blocks that grow until the last turn start is in view;
        line numbers in a format error count from the first line read.

        Returns:
            The text blocks of the assistant entries after the last typed or peer `user`
            entry, up to its `turn_duration` entry; an empty string when the transcript is
            absent or holds no turn.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        lines = self._final_lines(session)
        return "\n\n".join(line.message.text() for line in lines if line.message)

    def final_report_id(self, session: ClaudeSession) -> str:
        """The `uuid` of the last assistant entry that holds the final report's text.

        Returns:
            The uuid; an empty string when the last turn holds no assistant text.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        lines = self._final_lines(session)
        return (lines[-1].uuid or "") if lines else ""

    def holds_jarvis_message(self, session: ClaudeSession) -> bool:
        """True when the last turn holds a peer message that Jarvis sent.

        The message opens the turn or arrives inside it as an attachment.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        lines = self._tail_lines(session)
        start = max((i for i, line in enumerate(lines) if line.starts_turn), default=None)
        return start is not None and any(line.peer == PEER_LABEL for line in lines[start:])

    def jarvis_turn(self, session: ClaudeSession) -> JarvisTurn | None:
        """The turn that holds the last message Jarvis sent, wherever it sits in the transcript.

        Reads the file's tail in blocks that grow until such a turn is in view; turns that
        peers, task notifications or the owner start after it leave it as the answer.

        Returns:
            The turn, or None when the transcript is absent or no turn holds Jarvis's message.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        path = self.path(session)
        if not path.exists():
            return None
        size = path.stat().st_size
        block = _FIRST_BLOCK
        while True:
            found = _jarvis_turn(self._parse(path, self._read_tail(path, size, block)))
            if found is not None or block >= size:
                return found
            block *= 4

    def turn_ended(self, session: ClaudeSession) -> bool:
        """True when the last turn holds a `turn_duration` entry.

        Claude Code writes this record at turn end while background agents may still run.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        lines = self._tail_lines(session)
        start = max((i for i, line in enumerate(lines) if line.starts_turn), default=None)
        return start is not None and any(
            line.type == "system" and line.subtype == "turn_duration" for line in lines[start:]
        )

    def recent_messages(
        self, session: ClaudeSession, count: int, offset: int, assistant_only: bool
    ) -> list[tuple[str, str]]:
        """`count` messages of the main thread, skipping the `offset` most recent, oldest first.

        Reads the file's tail in blocks that grow until `count + offset` messages are in view.
        A message is the text of an assistant entry, labelled `assistant`, or the text of a typed
        or peer `user` entry, labelled `owner` or by the peer's name; `assistant_only` keeps the
        first kind.

        Returns:
            `(label, text)` pairs; an empty list when the transcript is absent or holds none.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        path = self.path(session)
        if not path.exists():
            return []
        size = path.stat().st_size
        block = _FIRST_BLOCK
        while True:
            found = self._messages(self._parse(path, self._read_tail(path, size, block)))
            if assistant_only:
                found = [m for m in found if m[0] == "assistant"]
            if len(found) >= count + offset or block >= size:
                end = len(found) - offset
                return found[max(0, end - count) : end] if end > 0 else []
            block *= 4

    def first_messages(
        self, session: ClaudeSession, count: int, offset: int
    ) -> list[tuple[str, str]]:
        """`count` messages of the main thread from the file's start, skipping `offset`.

        Streams the file forward and stops once `count` messages are read; labels follow
        `recent_messages`. The file's last line may be half written and is skipped when it
        holds invalid JSON.

        Raises:
            SessionFormatError: A line departs from the schema.
        """
        path = self.path(session)
        if not path.exists():
            return []
        found: list[tuple[str, str]] = []
        skipped = 0
        with path.open(encoding="utf-8", errors="replace") as file:
            lines = enumerate(file, start=1)
            pending = next(lines, None)
            while pending is not None:
                number, raw = pending
                pending = next(lines, None)
                line = self._parse_line(path, number, raw, last=pending is None)
                for message in self._messages([line] if line else []):
                    if skipped < offset:
                        skipped += 1
                        continue
                    found.append(message)
                    if len(found) == count:
                        return found
        return found

    def _messages(self, lines: list[TranscriptLine]) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for line in lines:
            if line.is_sidechain or line.message is None or not line.message.text():
                continue
            if line.type == "assistant":
                found.append(("assistant", line.message.text()))
            elif line.starts_turn:
                found.append((line.peer or "owner", line.message.text()))
        return found

    def _final_lines(self, session: ClaudeSession) -> list[TranscriptLine]:
        lines = self._tail_lines(session)
        start = max((i for i, line in enumerate(lines) if line.starts_turn), default=None)
        if start is None:
            return []
        found: list[TranscriptLine] = []
        for line in lines[start + 1 :]:
            if line.type == "system" and line.subtype == "turn_duration":
                break
            if line.type == "assistant" and not line.is_sidechain and line.message is not None:
                if line.message.text():
                    found.append(line)
        return found

    def _tail_lines(self, session: ClaudeSession) -> list[TranscriptLine]:
        path = self.path(session)
        if not path.exists():
            return []
        size = path.stat().st_size
        block = _FIRST_BLOCK
        while True:
            lines = self._parse(path, self._read_tail(path, size, block))
            if block >= size or any(line.starts_turn for line in lines):
                return lines
            block *= 4

    def _read_tail(self, path: Path, size: int, block: int) -> list[str]:
        with path.open("rb") as file:
            file.seek(max(0, size - block))
            raw = file.read().decode(errors="replace").splitlines()
        return raw if block >= size else raw[1:]

    def _parse(self, path: Path, raw: list[str]) -> list[TranscriptLine]:
        parsed = (
            self._parse_line(path, number, text, last=number == len(raw))
            for number, text in enumerate(raw, start=1)
        )
        return [line for line in parsed if line is not None]

    def _parse_line(self, path: Path, number: int, text: str, last: bool) -> TranscriptLine | None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            if last:
                return None
            raise SessionFormatError(path, f"line {number} holds invalid JSON") from exc
        if not isinstance(data, dict) or data.get("type") not in _READ_TYPES:
            return None
        try:
            return TranscriptLine.model_validate(data)
        except ValidationError as exc:
            raise SessionFormatError.from_validation(path, exc, f"line {number}") from exc


def _jarvis_turn(lines: list[TranscriptLine]) -> JarvisTurn | None:
    starts = [i for i, line in enumerate(lines) if line.starts_turn]
    for n in range(len(starts) - 1, -1, -1):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        turn = lines[starts[n] : end]
        if not any(line.peer == PEER_LABEL for line in turn):
            continue
        texts: list[TranscriptLine] = []
        ended = False
        for line in turn[1:]:
            if line.type == "system" and line.subtype == "turn_duration":
                ended = True
                break
            if line.type == "assistant" and not line.is_sidechain and line.message is not None:
                if line.message.text():
                    texts.append(line)
        return JarvisTurn(
            report="\n\n".join(line.message.text() for line in texts if line.message),
            report_id=(texts[-1].uuid or "") if texts else "",
            ended=ended,
            owner_after=any(_typed_by_owner(lines[i]) for i in starts[n + 1 :]),
        )
    return None


def _typed_by_owner(line: TranscriptLine) -> bool:
    kind = (line.origin or {}).get("kind")
    return line.peer is None and kind != "task-notification"
