import asyncio
from typing import Any

from jarvis.brain.speech_line import SpeechLine


class SpeechLedger:
    """The speech ids and statuses of System 1's `speak` calls in one session.

    `open()` takes the next id `S<n>` for a call the stream announced, and `complete()` sets the
    line's text from the call's whole input. `inject()` opens a line with its text for a call the
    session holds without the model's making it. `answer()` serves the handler of the call: it
    receives the first completed, unanswered line whose text equals the call's, and waits for the
    stream to complete one while none matches. `mark()` returns the number of lines opened so
    far, and `between()` returns the lines opened between two marks, the lines of one generation.
    `speak_ids()` maps the tool-use id of each call to its speech id. `played()` marks `queued`
    lines played in full; `drop()` removes lines that left the session. `abandon()` ends a query:
    the lines whose call never completed leave the session, and the answers the query left open
    are forgotten. `reset()` starts a new session: the ids keep rising and the lines still queued
    for playback stay, so a reply that plays on reaches its own lines.
    """

    def __init__(self) -> None:
        self._lines: list[SpeechLine] = []
        self._count = 0
        self._ready: list[SpeechLine] = []
        self._waiters: list[tuple[dict[str, Any], asyncio.Future[SpeechLine]]] = []

    def open(self, tool_use_id: str) -> SpeechLine:
        """Opens the `queued` line of the call `tool_use_id`."""
        self._count += 1
        line = SpeechLine(id=f"S{self._count}", tool_use_id=tool_use_id, status="queued")
        self._lines.append(line)
        return line

    def inject(self, tool_use_id: str, text: str) -> SpeechLine:
        """Opens a line of the call `tool_use_id` with `text`, outside every handler.

        The call is one the session holds without the model having made it: no handler answers it.
        """
        line = self.open(tool_use_id)
        line.text = text
        return line

    def complete(self, tool_use_id: str, args: dict[str, Any]) -> SpeechLine:
        """Sets the text of the call `tool_use_id` from its input `args` and returns its line.

        A call whose input carries no text leaves the session.
        """
        line = next(line for line in reversed(self._lines) if line.tool_use_id == tool_use_id)
        if args.get("text") is not None:
            line.text = str(args["text"])
        else:
            line.status = "dropped"
        for waiter in self._waiters:
            if line.text == waiter[0].get("text"):
                self._waiters.remove(waiter)
                waiter[1].set_result(line)
                return line
        self._ready.append(line)
        return line

    async def answer(self, args: dict[str, Any]) -> SpeechLine:
        """Returns the completed, unanswered line the handler call `args` belongs to.

        The line is the first whose text equals the call's; the call waits until the stream
        completes one.
        """
        line = next((line for line in self._ready if line.text == args.get("text")), None)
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

    def speak_ids(self) -> dict[str, str]:
        """Returns the speech id of each call, keyed by the call's tool-use id."""
        return {line.tool_use_id: line.id for line in self._lines}

    def played(self, ids: list[str]) -> None:
        """Marks the `queued` lines among `ids` as played in full."""
        for line in self._lines:
            if line.id in ids and line.status == "queued":
                line.status = "played"

    def drop(self, ids: list[str]) -> None:
        """Removes the lines among `ids` from the session."""
        for line in self._lines:
            if line.id in ids:
                line.status = "dropped"

    def abandon(self) -> None:
        """Ends a query: lines whose call never completed leave the session.

        The completed lines no handler answered and the handlers still waiting are forgotten.
        """
        for line in self._lines:
            if line.text is None:
                line.status = "dropped"
        self._ready.clear()
        while self._waiters:
            self._waiters.pop(0)[1].cancel()

    def reset(self) -> None:
        """Starts a new session: only the lines still queued for playback stay."""
        self.abandon()
        self._lines = [line for line in self._lines if line.status == "queued"]
