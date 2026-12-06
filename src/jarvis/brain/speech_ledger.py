import asyncio
from typing import Any

from jarvis.brain.speech_line import SpeechLine


class SpeechLedger:
    """The speech ids and statuses of System 1's `speak` calls in one session.

    `open()` takes the next id `S<n>` for a call the stream announced, `queued` when the room was
    quiet and `held` otherwise, and `complete()` sets the line's text from the call's whole input,
    a `repeat` taking the text of the line it names. `inject()` opens a `queued` line with its
    text for a call the session holds without the model's making it. `answer()` serves the
    handler of the call:
    it receives the first completed, unanswered line whose text (or `repeat` id) equals the
    call's, and waits for the stream to complete one while none matches. `mark()` returns the
    number of lines opened so far, and `between()` returns the lines opened between two marks,
    the lines of one generation. `played()`, `cut()` and `held()` move `queued` lines to their
    status; `drop()` removes lines that left the session. `deviations()` returns each cut and
    held line once. `abandon()` ends a query: the lines whose call never completed leave the
    session unless playback cut them, and the answers the query left open are forgotten. `reset()`
    starts a new session: the ids keep rising and the lines still queued for playback stay, so a
    reply that plays on reaches its own lines.
    """

    def __init__(self) -> None:
        self._lines: list[SpeechLine] = []
        self._count = 0
        self._ready: list[SpeechLine] = []
        self._waiters: list[tuple[dict[str, Any], asyncio.Future[SpeechLine]]] = []

    def open(self, tool_use_id: str, quiet: bool) -> SpeechLine:
        """Opens the line of the call `tool_use_id`; it is `queued` when `quiet`, else `held`."""
        self._count += 1
        line = SpeechLine(
            id=f"S{self._count}", tool_use_id=tool_use_id, status="queued" if quiet else "held"
        )
        self._lines.append(line)
        return line

    def inject(self, tool_use_id: str, text: str) -> SpeechLine:
        """Opens a `queued` line of the call `tool_use_id` with `text`, outside every handler.

        The call is one the session holds without the model having made it: no handler answers it.
        """
        line = self.open(tool_use_id, True)
        line.text = text
        return line

    def complete(self, tool_use_id: str, args: dict[str, Any]) -> SpeechLine:
        """Sets the text of the call `tool_use_id` from its input `args` and returns its line.

        A line whose `repeat` names no known line keeps no text and leaves the session.
        """
        line = next(line for line in reversed(self._lines) if line.tool_use_id == tool_use_id)
        if args.get("repeat") is not None:
            line.repeat_of = str(args["repeat"])
            line.text = self._known(line.repeat_of)
        elif args.get("text") is not None:
            line.text = str(args["text"])
        if line.text is None:
            line.status = "dropped"
        for waiter in self._waiters:
            if _matches(line, waiter[0]):
                self._waiters.remove(waiter)
                waiter[1].set_result(line)
                return line
        self._ready.append(line)
        return line

    def text(self, speech_id: str) -> str:
        """Returns the text of the line `speech_id`.

        Raises:
            KeyError: When no line of the session holds that id.
        """
        text = self._known(speech_id)
        if text is None:
            raise KeyError(speech_id)
        return text

    async def answer(self, args: dict[str, Any]) -> SpeechLine:
        """Returns the completed, unanswered line the handler call `args` belongs to.

        The line is the first whose text, or `repeat` id, equals the call's; the call waits until
        the stream completes one.
        """
        line = next((line for line in self._ready if _matches(line, args)), None)
        if line is not None:
            self._ready.remove(line)
            return line
        waiter: asyncio.Future[SpeechLine] = asyncio.get_running_loop().create_future()
        self._waiters.append((args, waiter))
        return await waiter

    def mark(self) -> int:
        """Returns the number of lines opened so far."""
        return self._count

    def between(self, start: int, end: int | None = None) -> list[SpeechLine]:
        """Returns the lines opened after mark `start` up to mark `end`, none of them dropped."""
        return [
            line
            for line in self._lines
            if line.status != "dropped"
            and start < line.number
            and (end is None or line.number <= end)
        ]

    def played(self, ids: list[str]) -> None:
        """Marks the `queued` lines among `ids` as played in full."""
        self._move(ids, "played")

    def cut(self, speech_id: str, spoken_prefix: str) -> None:
        """Marks the `queued` line `speech_id` as cut after `spoken_prefix`."""
        for line in self._lines:
            if line.id == speech_id and line.status == "queued":
                line.status = "cut"
                line.spoken = spoken_prefix

    def held(self, ids: list[str]) -> None:
        """Marks the `queued` lines among `ids` as held."""
        self._move(ids, "held")

    def drop(self, ids: list[str]) -> None:
        """Removes the lines among `ids` from the session."""
        for line in self._lines:
            if line.id in ids:
                line.status = "dropped"

    def deviations(self) -> list[SpeechLine]:
        """Returns the cut and held lines not yet reported and marks them reported."""
        lines = [
            line for line in self._lines if line.status in ("cut", "held") and not line.reported
        ]
        for line in lines:
            line.reported = True
        return lines

    def abandon(self) -> None:
        """Ends a query: lines whose call never completed leave the session unless cut.

        The completed lines no handler answered and the handlers still waiting are forgotten.
        """
        for line in self._lines:
            if line.text is None and line.status != "cut":
                line.status = "dropped"
        self._ready.clear()
        while self._waiters:
            self._waiters.pop(0)[1].cancel()

    def reset(self) -> None:
        """Starts a new session: only the lines still queued for playback stay."""
        self.abandon()
        self._lines = [line for line in self._lines if line.status == "queued"]

    def _known(self, speech_id: str) -> str | None:
        return next(
            (
                line.text
                for line in self._lines
                if line.id == speech_id and line.status != "dropped"
            ),
            None,
        )

    def _move(self, ids: list[str], status: Any) -> None:
        for line in self._lines:
            if line.id in ids and line.status == "queued":
                line.status = status


def _matches(line: SpeechLine, args: dict[str, Any]) -> bool:
    if args.get("repeat") is not None:
        return line.repeat_of == str(args["repeat"])
    return line.repeat_of is None and line.text == args.get("text")
