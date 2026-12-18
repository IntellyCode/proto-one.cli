import time
from collections.abc import AsyncIterator, Callable

from loguru import logger

from jarvis.contracts import AnswerUnit, HumourType, SpokenClause
from jarvis.signals.reply_reader import ReplyReader


class Voice:
    """The speaking path of a turn: System 1's answer sentences, spoken as written.

    `speak()` reads each `AnswerUnit` with `ReplyReader` and yields it as a `SpokenClause` on the
    answer lane, one clause per sentence, in arrival order, each carrying the sentence as the
    model wrote it. A unit read as `<|nothing|>` stays silent. The humour tags of the run are
    kept in `last_humour_types`, in clause order, and the time from the start of `speak()` to
    the first clause is logged.
    """

    def __init__(self, reader: ReplyReader, now: Callable[[], float] = time.monotonic):
        self._reader = reader
        self._now = now
        self._humour: list[HumourType] = []

    @property
    def last_humour_types(self) -> list[HumourType]:
        """Returns the humour types tagged in the latest spoken clauses, in clause order."""
        return self._humour

    async def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]:
        """Yields each answer unit as a spoken clause on the answer lane.

        Args:
            units: System 1's answer sentences.

        Yields:
            One clause per sentence that has words to say.
        """
        self._humour = []
        started = self._now()
        first: float | None = None
        silent = 0
        try:
            async for unit in units:
                reply = self._reader.read(unit.text)
                if reply.nothing or not reply.text.strip():
                    logger.debug("Sentence silent: chars={}", len(unit.text))
                    silent += 1
                    continue
                logger.debug("Sentence spoken: chars={}", len(reply.text))
                self._humour += reply.humour
                if first is None:
                    first = self._now() - started
                written = self._reader.strip(unit.text)
                yield SpokenClause(
                    text=reply.text,
                    lane="answer",
                    written=written,
                    speech_id=unit.speech_id,
                    opener=unit.opener,
                )
        finally:
            logger.debug(
                "Voice turn: first_word_took_s={} silent={}",
                "none" if first is None else f"{first:.2f}",
                silent,
            )
