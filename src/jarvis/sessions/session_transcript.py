import json
import re
from pathlib import Path

from pydantic import ValidationError

from jarvis.contracts.records import ClaudeSession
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
        lines: list[TranscriptLine] = []
        for number, text in enumerate(raw, start=1):
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                if number == len(raw):
                    break
                raise SessionFormatError(path, f"line {number} holds invalid JSON") from exc
            if not isinstance(data, dict) or data.get("type") not in _READ_TYPES:
                continue
            try:
                lines.append(TranscriptLine.model_validate(data))
            except ValidationError as exc:
                raise SessionFormatError.from_validation(path, exc, f"line {number}") from exc
        return lines
