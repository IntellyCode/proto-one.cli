import math
from collections.abc import Awaitable, Callable

from jarvis.contracts import SpeechOutputPort

WORD_POLL_S = 0.01
WORD_POLLS = 200


class WordCut:
    """The next word boundary of the clause being played, and the wait for it.

    Words count as equal shares of the clause. `point()` reads the playing clause, fixes the
    boundary after the word being played and returns the clause with its words up to that
    boundary, or None between clauses. `wait()` returns at the boundary, when the clause
    changes or ends, or after `WORD_POLLS` polls of `WORD_POLL_S`; between clauses it returns
    at once.
    """

    def __init__(
        self, speech_out: SpeechOutputPort, sleep: Callable[[float], Awaitable[None]]
    ):
        self._speech_out = speech_out
        self._sleep = sleep
        self._clause: str | None = None
        self._boundary = 0.0

    def point(self) -> tuple[str, str] | None:
        """Returns the playing clause and its words up to the next boundary, or None."""
        progress = self._speech_out.current_clause_progress()
        if progress is None or not progress[0].split():
            self._clause = None
            return None
        words = progress[0].split()
        heard = math.floor(progress[1] * len(words)) + 1
        self._clause = progress[0]
        self._boundary = heard / len(words)
        return progress[0], " ".join(words[:heard])

    async def wait(self):
        """Returns once the boundary `point()` fixed is reached."""
        if self._clause is None:
            return
        for _ in range(WORD_POLLS):
            now = self._speech_out.current_clause_progress()
            if now is None or now[0] != self._clause or now[1] >= self._boundary:
                return
            await self._sleep(WORD_POLL_S)
