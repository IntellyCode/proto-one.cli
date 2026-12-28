import asyncio
import time
from collections.abc import AsyncIterator

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
)
from jarvis.ids import new_id
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import ReplyReader
from jarvis.speech.joined_text import joined_text

END = object()


class SpokenReply:
    """The answer units of one reply and their speech, each sentence spoken as written.

    `start` takes the units of a responder stream; `speak` sends them to speech output as one
    utterance and returns its result. `paused` carries a usage pause, `connection` a lost
    connection and `failed` any failure. `text` joins the units, and `opener` is the written text
    of the opener clauses.
    """

    def __init__(self, speech_out: SpeechOutputPort):
        self._speech_out = speech_out
        self._reader = ReplyReader()
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._pump: asyncio.Task[None] | None = None
        self.results: list[SpokenResult] = []
        self.paused: str | None = None
        self.connection = False
        self.failed = False
        self._units: list[str] = []
        self._openers: list[str] = []

    @property
    def text(self) -> str:
        """The text of every unit the stream produced."""
        return "".join(self._units)

    @property
    def opener(self) -> str:
        """The written text of the opener clauses, joined; empty when no opener was spoken."""
        return joined_text(self._openers)

    @property
    def played_ids(self) -> list[str]:
        """The speech ids whose clauses played in full, in spoken order."""
        return [i for result in self.results for i in result.played_ids]

    @property
    def said(self) -> bool:
        """Whether the utterance spoke words."""
        return any(result.text_spoken for result in self.results)

    def start(self, units: AsyncIterator[AnswerUnit]):
        """Pumps `units` into the queue as a task."""
        self._pump = asyncio.create_task(self._run(units))

    async def speak(self) -> list[SpokenResult]:
        """Speaks the units until the stream ends and returns the results."""
        self.results.append(await self._speech_out.say(self._clauses(), new_id("U")))
        return self.results

    async def close(self):
        """Ends the pump."""
        if self._pump is not None and not self._pump.done():
            self._pump.cancel()
        if self._pump is not None:
            await asyncio.gather(self._pump, return_exceptions=True)

    async def _run(self, units: AsyncIterator[AnswerUnit]):
        try:
            async for unit in units:
                self._units.append(unit.text)
                self._queue.put_nowait(unit)
        except UsagePausedError as error:
            self.failed = True
            self.paused = str(error)
        except ConnectionTroubleError as error:
            logger.warning("Reply lost its connection (role responder): {}", error)
            self.failed = self.connection = True
        except Exception as error:
            if connection_trouble(error):
                logger.warning("Reply lost its connection (role responder): {}", error)
                self.connection = True
            else:
                logger.exception("Reply failed")
            self.failed = True
        finally:
            self._queue.put_nowait(END)

    async def _read(self) -> AsyncIterator[AnswerUnit]:
        while True:
            item = await self._queue.get()
            if item is END:
                return
            yield item

    async def _clauses(self) -> AsyncIterator[SpokenClause]:
        started = time.monotonic()
        first: float | None = None
        silent = 0
        try:
            async for unit in self._read():
                text = self._reader.read(unit.text)
                if not text:
                    logger.debug("Sentence silent: chars={}", len(unit.text))
                    silent += 1
                    continue
                logger.debug("Sentence spoken: chars={}", len(text))
                if first is None:
                    first = time.monotonic() - started
                written = self._reader.strip(unit.text)
                if unit.opener:
                    self._openers.append(written)
                yield SpokenClause(
                    text=text, written=written, speech_id=unit.speech_id, opener=unit.opener
                )
        finally:
            logger.debug(
                "Voice turn: first_word_took_s={} silent={}",
                "none" if first is None else f"{first:.2f}",
                silent,
            )
