import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Literal

from loguru import logger

from jarvis.contracts import (
    AnswerUnit,
    ClauseSpeakerPort,
    HumourType,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
    ThoughtFate,
)
from jarvis.ids import new_id
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.answer_queue import drop_answer_units
from jarvis.turns.word_cut import WordCut

END = object()
CUT = object()
BOUNDARY_POLL_S = 0.01
ThoughtReply = Literal["spoke", "silent", "cut"]
SegmentState = Literal["waiting", "speaking", "ending"]


class SpokenReply:
    """The answer units of one reply and their speech, cut over when System 1 is steered.

    `start` pumps the units of a responder stream into a queue; `speak` reads them through the
    voice into speech output and returns the spoken results, one per utterance. A steer the
    responder takes drops the units that wait in the queue, lets the clause that is playing
    finish, stops the audio at the end of that clause and speaks the units of the steered reply
    as the next utterance. A steer given a `WordCut` stops the audio at that cut's word boundary.
    `steer` records its thought on the segment the steer opens; a steer that arrives while a cut
    waits unread joins that cut's segment, so both thoughts share the segment's outcome. A
    segment that starts while a cut waits unread ends at that cut, and the waiting thoughts
    belong to the segment after it. After `speak`, `steered` maps each thought to `"spoke"` when
    its segment spoke words, `"silent"` when its segment ended with the reply `<|nothing|>`, and
    `"cut"` when the reply stopped or closed before its segment spoke; `resolve` reports these as
    thought fates. The segment of speech is `waiting` between utterances, `speaking` once
    `speak` starts one, and `ending` once its cut is read from the queue or reached at a word; a
    steer in progress and a cut that waits unread each hold across segments. `streaming` is true
    while the pump runs.
    The pump records a usage pause in `paused`, a lost connection in `connection` and any other
    error in `failed`, and calls `on_unit` for each unit. `on_heard` receives the spoken text of
    each segment a steer cut, when the segment's `say` returns and in `close` for a cut segment
    still open. `text` joins the units, `humour_types` and `humour_clauses` list the humour tags
    of the spoken clauses in spoken order, and `repaired` is true when a steered utterance spoke.
    A segment the reply cuts itself, by a steer or after `own_stop()`, keeps its cut in `results`
    with `was_stopped` false. Time for the boundary poll comes from `sleep`.
    """

    def __init__(
        self,
        speech_out: SpeechOutputPort,
        voice: ClauseSpeakerPort,
        on_unit: Callable[[], None],
        on_heard: Callable[[str], None],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._speech_out = speech_out
        self._voice = voice
        self._on_unit = on_unit
        self._on_heard = on_heard
        self._sleep = sleep
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._pump: asyncio.Task[None] | None = None
        self._boundary: asyncio.Task[None] | None = None
        self._steering = False
        self._cut_pending = False
        self._segment: SegmentState = "waiting"
        self._own_stop = False
        self._current: list[str] = []
        self._next_thoughts: list[str] = []
        self._spoken_current: list[str] = []
        self._index = 0
        self.results: list[SpokenResult] = []
        self.paused: str | None = None
        self.connection = False
        self.failed = False
        self.repaired = False
        self.humour_types: list[HumourType] = []
        self.humour_clauses: list[int] = []
        self.steered: dict[str, ThoughtReply] = {}
        self._units: list[str] = []

    @property
    def text(self) -> str:
        """The text of every unit the stream produced."""
        return "".join(self._units)

    @property
    def said(self) -> bool:
        """Whether any utterance spoke words."""
        return any(result.text_spoken for result in self.results)

    @property
    def streaming(self) -> bool:
        """Whether the pump still delivers units."""
        return self._pump is not None and not self._pump.done()

    def start(self, units: AsyncIterator[AnswerUnit]):
        """Pumps `units` into the queue as a task."""
        self._pump = asyncio.create_task(self._run(units))

    async def speak(self) -> list[SpokenResult]:
        """Speaks the units until the stream ends and returns the results, one per utterance."""
        while True:
            if not self._cut_pending:
                self._current = self._next_thoughts
                self._next_thoughts = []
            self._own_stop = False
            self._spoken_current = []
            self._segment = "speaking"
            result = await self._speech_out.say(self._clauses(), new_id("U"))
            ended = self._segment == "ending"
            self._segment = "waiting"
            self._cancel_boundary()
            self._settle(result, ended)
            self.results.append(
                result.model_copy(update={"was_stopped": False})
                if result.was_stopped and (ended or self._own_stop)
                else result
            )
            if not ended:
                self._close_pending()
                return self.results

    async def steer(
        self, steering: Awaitable[bool], thought_id: str, word: WordCut | None = None
    ) -> bool:
        """Awaits `steering` and, when the responder took it, cuts the speech over.

        Returns whether the responder took it. A steer that arrives while a cut waits unread
        joins that cut's segment. A steer given a `WordCut` stops the audio at that cut's word
        boundary.
        """
        self._steering = True
        try:
            taken = await steering
        finally:
            self._steering = False
        if not taken:
            return False
        self._next_thoughts.append(thought_id)
        drop_answer_units(self._queue)
        if not self._cut_pending:
            self._queue.put_nowait(CUT)
            self._cut_pending = True
            self._cancel_boundary()
            self._boundary = asyncio.create_task(
                self._cut_at_word(word) if word is not None else self._cut_at_boundary()
            )
        return True

    def own_stop(self):
        """Marks the next stop of the playing utterance as the reply's own cut."""
        self._own_stop = True

    async def close(self):
        """Ends the pump and the boundary watch and marks the thoughts still waiting as cut."""
        for task in (self._pump, self._boundary):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(
            *(t for t in (self._pump, self._boundary) if t is not None), return_exceptions=True
        )
        if self._segment == "ending":
            self._on_heard(" ".join(self._spoken_current))
        self._close_pending()

    def resolve(
        self, resolved: Callable[[str, ThoughtFate | None, str | None], None], turn_id: str | None
    ):
        """Reports the fate of every thought a steer delivered to `resolved`.

        A thought is `voiced` with `turn_id` when its segment spoke, `declined` when its segment
        ended with `<|nothing|>`, and None when the reply stopped before its segment spoke.
        """
        for thought_id, outcome in self.steered.items():
            if outcome == "spoke":
                resolved(thought_id, "voiced", turn_id)
            elif outcome == "silent":
                resolved(thought_id, "declined", None)
            else:
                resolved(thought_id, None, None)

    def _settle(self, result: SpokenResult, ended: bool):
        if result.text_spoken:
            outcome: ThoughtReply = "spoke"
        elif ended or result.was_stopped:
            outcome = "cut"
        else:
            outcome = "silent"
        for thought_id in self._current:
            self.steered[thought_id] = outcome
            if outcome == "spoke":
                self.repaired = True
        self._current = []
        if ended or (result.was_stopped and self._cut_pending):
            self._on_heard(result.text_spoken)

    def _close_pending(self):
        for thought_id in [*self._current, *self._next_thoughts]:
            self.steered[thought_id] = "cut"
        self._current = []
        self._next_thoughts = []

    async def _run(self, units: AsyncIterator[AnswerUnit]):
        try:
            async for unit in units:
                self._on_unit()
                self._units.append(unit.text)
                if not self._steering:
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
            if item is CUT:
                if self._segment == "speaking":
                    self._segment = "ending"
                self._cut_pending = False
                return
            yield item

    async def _clauses(self) -> AsyncIterator[SpokenClause]:
        tagged = 0
        async for clause in self._voice.speak(self._read()):
            current = None
            if clause.text.strip():
                current = self._index
                self._spoken_current.append(clause.text.strip())
                self._index += 1
            humour = self._voice.last_humour_types
            if len(humour) > tagged:
                added = len(humour) - tagged
                self.humour_types.extend(humour[tagged:])
                tagged = len(humour)
                if current is not None:
                    self.humour_clauses.extend([current] * added)
            yield clause

    async def _cut_at_boundary(self):
        playing = self._speech_out.current_clause_text()
        while playing is not None and self._speech_out.current_clause_text() == playing:
            await self._sleep(BOUNDARY_POLL_S)
        self._speech_out.stop()

    async def _cut_at_word(self, word: WordCut):
        await word.wait()
        self._speech_out.stop()
        if self._cut_pending and not self._own_stop:
            self._cut_pending = False
            if self._segment == "speaking":
                self._segment = "ending"
            if not self._queue.empty():
                self._queue.get_nowait()

    def _cancel_boundary(self):
        if self._boundary is not None and not self._boundary.done():
            self._boundary.cancel()
