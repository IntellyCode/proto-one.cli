import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.config.voice_config import VoiceConfig
from jarvis.contracts import (
    AnswerUnit,
    HandoverState,
    Heard,
    HumourType,
    MindEvent,
    Reply,
    SpokenClause,
    SystemPhase,
    ThinkingParagraph,
)
from jarvis.people.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import ReplyReader
from jarvis.voice.aside import Aside
from jarvis.voice.aside_gate import AsideGate
from jarvis.voice.floor_clock import FloorClock
from jarvis.voice.line_drafter import LineDrafter
from jarvis.voice.prompt_rendering import answer_prompt, aside_prompt, opening_prompt
from jarvis.voice.voice_session import BudgetSpentError, VoiceSession

if TYPE_CHECKING:
    from jarvis.brain.conversation_summarizer import ConversationSummarizer

END = object()
WORDED = object()
TICK_S = 0.1


class Voice:
    """The one voice that words the opening line, the asides and the answer of a turn.

    The words heard arrive as `Heard`, one run per speaker, and every prompt carries one speech
    line per run; the answer and the aside requests address the last run's speaker.
    `draft()` has `LineDrafter` draft the first line on the voice session at a pause from the
    words heard so far and the lines of the voice's latest turn; `discard_draft()` drops it, and
    the voice's next query opens with the dropped line as an `[Unspoken]` line. `opening()`
    returns the draft when the words it was drafted from cover the committed words, and otherwise
    asks `VoiceSession` for a fresh line from the committed words. A `<|nothing|>` first line
    leaves the opening unsaid. A drafted line joins the voice session's history once speech
    output takes it from `speak()`. Every reply, the mind's answer units included, is read by
    `ReplyReader`.

    `speak()` yields `SpokenClause`s in spoken order, the opening line first on the bridge lane.
    An `AnswerUnit` the reader reads as `<|nothing|>` stays unsaid. Each other `AnswerUnit` is
    sent to `VoiceSession` with the words heard, the clauses already spoken and the current voice
    lines as it arrives, one query at a time in arrival order while earlier clauses play, and each
    worded sentence is yielded on the answer lane in that order.
    Each `ThinkingParagraph` feeds `AsideGate`; when `FloorClock` releases a due aside, the voice
    words it from the excerpt, and the aside is yielded on the answer lane. A request for more
    time plays in place of an aside after `wait_after_s`. The first answer unit ends the
    narration, dropping a held aside and interrupting the aside being worded.

    A sentence that meets a query failure or an empty reply is asked again, `retries` times with a
    doubling backoff, and a `<|nothing|>` reply leaves it unsaid. The first worded reply is
    spoken. When every attempt meets a connection, timeout or API failure, the voice speaks the
    next `connection_line` and ends the answer.

    The session stays open across turns. Its history holds the speech heard, the mind's thinking
    excerpts and every line the voice said, as paradigm lines. At the configured context it hands
    over to a
    session seeded with a summary and the most recent lines word for word.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: VoiceConfig,
        reader: ReplyReader,
        style: Callable[[], Awaitable[str]],
        playing: Callable[[], bool],
        prompt: Path,
        cwd: Path,
        owner: OwnerName,
        summarizer: "ConversationSummarizer",
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._session = VoiceSession(gateway, config, prompt, cwd, style, summarizer)
        self._config = config
        self._drafter = LineDrafter(self._session, style, reader)
        self._reader = reader
        self._style = style
        self._playing = playing
        self._owner = owner
        self._now = now
        self._sleep = sleep
        self._humour: list[HumourType] = []
        self._connection_trouble = False
        self._line_index = 0
        self._unspoken: list[str] = []
        self._said: list[str] = []
        self._opener: Reply | None = None
        self._drafted = False
        self._commit_s = 0.0
        self._commit_clock = ""

    @property
    def last_humour_types(self) -> list[HumourType]:
        """Returns the humour types tagged in the latest spoken clauses, in clause order."""
        return self._humour

    @property
    def connection_trouble(self) -> bool:
        """Returns whether the latest turn lost its connection while being worded."""
        return self._connection_trouble

    @property
    def unspoken(self) -> list[str]:
        """Returns the answer sentences the voice left out, in order."""
        return list(self._unspoken)

    def connection_line(self) -> str:
        """Returns the next connection-trouble line and records it as said."""
        self._connection_trouble = True
        line = self._next_connection_line()
        self._session.said(line)
        return line

    async def start(self) -> SystemPhase:
        """Connects the voice session, as `VoiceSession.start`."""
        return await self._session.start()

    async def close(self):
        """Cancels the running draft and disconnects the voice session."""
        await self._drafter.close()
        await self._session.close()

    def snapshot(self) -> HandoverState:
        """Returns the voice session's history, as `VoiceSession.snapshot`."""
        return self._session.snapshot()

    def restore(self, state: HandoverState):
        """Sets the voice session's history from `state`, before `start`."""
        self._session.restore(state)

    def draft(self, heard: Heard):
        """Starts drafting the turn's first line from `heard`, replacing any earlier draft."""
        self._drafter.draft(heard, self._said)

    def discard_draft(self):
        """Cancels the current draft and drops its line."""
        self._drafter.discard()

    async def opening(self, heard: Heard) -> str:
        """Returns the turn's first line for `heard`, empty when it stays unsaid.

        Args:
            heard: The speakers' words as the turn was committed, one run per speaker.

        Returns:
            The draft when its source words cover `heard`, otherwise a line the voice session
            words from `heard`; an empty string when the line is `<|nothing|>`, usage is spent or
            the query fails.
        """
        self._commit_s = self._now()
        self._commit_clock = time.strftime("%H:%M:%S")
        self._opener = await self._drafter.take(heard)
        self._drafted = self._opener is not None
        if self._opener is None:
            self._opener = await self._fresh_opening(heard)
        text = self._opener.text if self._opener is not None else ""
        if self._drafted:
            outcome = f"played (covered): {text!r}" if text else "unsaid (nothing)"
        else:
            outcome = f"replaced (uncovered): {text!r}" if text else "unsaid (nothing)"
        logger.info("First line {}", outcome)
        return text

    async def _fresh_opening(self, heard: Heard) -> Reply | None:
        if not self._session.available:
            return None
        try:
            prompt = opening_prompt(heard, [], await self._style())
            return self._reader.read(await self._session.word(prompt))
        except UsagePausedError:
            logger.info("Voice opening skipped: usage paused")
        except BudgetSpentError as error:
            logger.warning("Voice opening skipped: {}", error)
        except ConnectionTroubleError as error:
            logger.warning("Voice opening failed: {}", error)
        except Exception:
            logger.exception("Voice opening failed")
        return None

    async def speak(
        self, opener: str | None, heard: Heard, mind_events: AsyncIterator[MindEvent]
    ) -> AsyncIterator[SpokenClause]:
        """Yields the turn's clauses in spoken order, the opening line first.

        Args:
            opener: The opening line `opening()` worded, or None without one.
            heard: The speakers' words being answered; the last run's speaker is addressed.
            mind_events: The mind's answer sentences and thinking paragraphs.

        Yields:
            The opening line, the asides and the worded answer sentences.
        """
        spoken: list[str] = []
        self._humour = []
        self._connection_trouble = False
        first_sound: float | None = None
        first_answer: float | None = None
        asides = 0
        unsaid = 0
        if opener:
            spoken.append(opener)
            first_sound = self._now()
            yield SpokenClause(text=opener, lane="bridge", opener=True)
            if self._drafted:
                self._session.said(opener)
        self._opener, self._drafted = None, False
        queue: asyncio.Queue[object] = asyncio.Queue()
        reader = asyncio.create_task(_read(mind_events, queue))
        gate = AsideGate(self._config)
        clock = FloorClock(self._config, self._playing, self._now(), opener=bool(opener))
        held: str | None = None
        phrasing: asyncio.Task[None] | None = None
        narrating = self._config.enabled
        waited = False
        first_excerpt = True
        wording: deque[asyncio.Task[tuple[Reply | None, bool]]] = deque()
        ended = False
        try:
            while True:
                if ended:
                    await asyncio.wait([wording[0]])
                    item = None
                else:
                    try:
                        item = await asyncio.wait_for(queue.get(), TICK_S)
                    except TimeoutError:
                        item = None
                if item is END:
                    ended = True
                    if not wording:
                        break
                now = self._now()
                clock.watch(now)
                match item:
                    case AnswerUnit():
                        if narrating:
                            narrating, held = False, None
                            if phrasing is not None:
                                await self._stop_phrasing(phrasing)
                                phrasing = None
                        if self._reader.read(item.text).nothing:
                            logger.info("Voice reply: <|nothing|>")
                            unsaid += 1
                        else:
                            previous = wording[-1] if wording else None
                            wording.append(
                                asyncio.create_task(
                                    self._word_after(previous, heard, item.text, queue)
                                )
                            )
                    case ThinkingParagraph():
                        if narrating:
                            gate.add(item.text)
                    case Aside():
                        if narrating:
                            phrasing, held = None, item.text or None
                    case BaseException():
                        raise item
                troubled = False
                while wording and wording[0].done():
                    reply, troubled = wording.popleft().result()
                    logger.info("Voice reply: {}", repr(reply.text) if reply else "<|nothing|>")
                    if reply is None:
                        unsaid += 1
                    else:
                        spoken.append(reply.text)
                        if first_answer is None:
                            first_answer = self._now()
                        if first_sound is None:
                            first_sound = self._now()
                        yield SpokenClause(text=reply.text, lane="answer")
                    if troubled:
                        break
                if troubled or (ended and not wording):
                    break
                if not narrating:
                    continue
                if held is not None and clock.releases(now):
                    logger.info("Voice aside at {!r}", held)
                    clock.spoke(now)
                    spoken.append(held)
                    asides += 1
                    if first_sound is None:
                        first_sound = self._now()
                    yield SpokenClause(text=held, lane="answer")
                    held = None
                if held is None and phrasing is None:
                    request = None
                    if not waited and clock.wait_due(now):
                        waited, request = True, ""
                    elif (excerpt := gate.take(first=first_excerpt)) is not None:
                        if first_excerpt:
                            logger.info("First thinking excerpt at {!r}", excerpt)
                            first_excerpt = False
                        request = excerpt
                    if request is not None:
                        phrasing = asyncio.create_task(self._phrase(heard, request, queue))
        finally:
            logger.info(
                "Voice turn: commit {} first_sound {} first_answer {} asides {} unsaid {}",
                self._commit_clock,
                _seconds(self._commit_s, first_sound),
                _seconds(self._commit_s, first_answer),
                asides,
                unsaid,
            )
            self._said = spoken
            for task in wording:
                task.cancel()
            await asyncio.gather(*wording, return_exceptions=True)
            if phrasing is not None:
                await self._stop_phrasing(phrasing)
            if not reader.done():
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)

    async def _word_after(
        self,
        previous: asyncio.Task[tuple[Reply | None, bool]] | None,
        heard: Heard,
        unit: str,
        queue: asyncio.Queue[object],
    ) -> tuple[Reply | None, bool]:
        """Words `unit` once `previous` is done; returns the reply and whether trouble ended it."""
        try:
            if previous is not None:
                await asyncio.wait([previous])
            if self._connection_trouble:
                return None, True
            reply = await self._answer_clause(heard, unit)
            return reply, self._connection_trouble
        finally:
            queue.put_nowait(WORDED)

    async def _answer_clause(self, heard: Heard, unit: str) -> Reply | None:
        if not self._session.available:
            refusal = self._session.refusal
            self._session.said(refusal)
            return _plain(refusal)
        style = await self._style()
        prompt = answer_prompt(heard, unit, style)
        return await self._worded(unit, prompt)

    async def _worded(self, unit: str, prompt: str) -> Reply | None:
        """Returns the worded sentence, before the retries or the connection line."""
        attempts = self._config.retries + 1
        connection_failures = 0
        for attempt in range(attempts):
            if not self._session.available:
                refusal = self._session.refusal
                self._session.said(refusal)
                return _plain(refusal)
            try:
                reply = self._reader.read(await self._session.word(prompt))
            except UsagePausedError:
                raise
            except BudgetSpentError as error:
                logger.warning(
                    "Voice session budget spent (attempt {} of {}): {}",
                    attempt + 1,
                    attempts,
                    error,
                )
            except ConnectionTroubleError as error:
                connection_failures += 1
                logger.opt(exception=error).warning(
                    "Voice query failed (attempt {} of {}): {}",
                    attempt + 1,
                    attempts,
                    error,
                )
            except Exception as error:
                if connection_trouble(error):
                    connection_failures += 1
                logger.opt(exception=error).warning(
                    "Voice query failed (attempt {} of {}): {}",
                    attempt + 1,
                    attempts,
                    error,
                )
            else:
                if reply.nothing:
                    logger.info("Voice leaves the answer sentence unsaid: {!r}", unit)
                    return None
                if reply.text:
                    self._humour += reply.humour
                    return reply
                logger.warning(
                    "Voice gave an empty reply (attempt {} of {}): {!r}",
                    attempt + 1,
                    attempts,
                    unit,
                )
            if attempt < attempts - 1:
                await self._sleep(self._config.retry_backoff_s * 2**attempt)
        self._unspoken.append(unit)
        if connection_failures == attempts:
            return _plain(self.connection_line())
        logger.warning("Voice could not speak the answer sentence: {!r}", unit)
        return None

    def _next_connection_line(self) -> str:
        lines = self._config.connection_line
        self._line_index += 1
        return lines[(self._line_index - 1) % len(lines)].format(owner=self._owner.label)

    async def _phrase(self, heard: Heard, excerpt: str, queue: asyncio.Queue[object]):
        text = ""
        try:
            prompt = aside_prompt(heard, excerpt, await self._style())
            reply = self._reader.read(await self._session.word(prompt))
            self._humour += reply.humour
            text = reply.text
            logger.info("Voice {}: {!r}", "aside" if excerpt else "wait request", text)
        except UsagePausedError:
            logger.info("Voice aside skipped: usage paused")
            text = ""
        except ConnectionTroubleError as error:
            logger.warning("Voice aside failed: {}", error)
            text = ""
        except Exception:
            logger.exception("Voice aside failed")
            text = ""
        queue.put_nowait(Aside(text=text))

    async def _stop_phrasing(self, task: asyncio.Task[None]):
        try:
            if not task.done():
                await self._session.interrupt()
            await task
        except Exception:
            logger.exception("Voice aside interrupt failed")


async def _read(events: AsyncIterator[MindEvent], queue: asyncio.Queue[object]):
    try:
        async for event in events:
            if isinstance(event, AnswerUnit):
                logger.info("Mind sentence: {!r}", event.text)
            queue.put_nowait(event)
    except Exception as error:
        queue.put_nowait(error)
    finally:
        queue.put_nowait(END)


def _plain(text: str) -> Reply:
    """Returns `text` as a plain reply."""
    return Reply(text=text, humour=[], nothing=False)


def _seconds(start: float, end: float | None) -> str:
    """Returns the seconds from `start` to `end`, or `none` when `end` is unset."""
    return "none" if end is None else f"{end - start:.2f}s"


