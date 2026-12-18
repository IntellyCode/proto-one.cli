import asyncio
from collections.abc import AsyncIterator

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    ClauseSpeakerPort,
    HumourType,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
)
from jarvis.ids import new_id
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.speech.joined_text import joined_text

END = object()


class SpokenReply:
    """The answer units of one reply and their speech.

    `start` pumps the units of a responder stream into a queue; `speak` reads them through the
    voice into speech output as one utterance and returns its spoken result. `streaming` is true
    while the pump runs. The pump records a usage pause in `paused`, a lost connection in
    `connection` and any other error in `failed`. `text` joins the units, and `humour_types` and
    `humour_clauses` list the humour tags of the spoken clauses in spoken order. `opener` is the
    written text of the opener clauses, joined.
    """

    def __init__(self, speech_out: SpeechOutputPort, voice: ClauseSpeakerPort):
        self._speech_out = speech_out
        self._voice = voice
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._pump: asyncio.Task[None] | None = None
        self._index = 0
        self.results: list[SpokenResult] = []
        self.paused: str | None = None
        self.connection = False
        self.failed = False
        self.humour_types: list[HumourType] = []
        self.humour_clauses: list[int] = []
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

    @property
    def streaming(self) -> bool:
        """Whether the pump still delivers units."""
        return self._pump is not None and not self._pump.done()

    def start(self, units: AsyncIterator[AnswerUnit]):
        """Pumps `units` into the queue as a task."""
        self._pump = asyncio.create_task(self._run(units))

    async def speak(self) -> list[SpokenResult]:
        """Speaks the units until the stream ends and returns the result."""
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
        tagged = 0
        async for clause in self._voice.speak(self._read()):
            current = None
            if clause.text.strip():
                current = self._index
                self._index += 1
            humour = self._voice.last_humour_types
            if len(humour) > tagged:
                added = len(humour) - tagged
                self.humour_types.extend(humour[tagged:])
                tagged = len(humour)
                if current is not None:
                    self.humour_clauses.extend([current] * added)
            if clause.opener:
                self._openers.append(clause.written or "")
            yield clause
