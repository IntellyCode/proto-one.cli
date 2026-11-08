import asyncio
import re
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.config.voice_config import VoiceConfig
from jarvis.contracts import (
    AnswerUnit,
    HumourType,
    MindEvent,
    SpokenClause,
    ThinkingParagraph,
)
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import ConnectionTroubleError, connection_trouble
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.voice.aside import Aside
from jarvis.voice.aside_gate import AsideGate
from jarvis.voice.floor_clock import FloorClock
from jarvis.voice.prompt_rendering import answer_prompt, aside_prompt, opening_prompt
from jarvis.voice.text_cleaning import clean
from jarvis.voice.voice_session import NOTHING, BudgetSpentError, VoiceSession

if TYPE_CHECKING:
    from jarvis.brain.conversation_summarizer import ConversationSummarizer
    from jarvis.voice.aside_validator import AsideValidator

END = object()
TICK_S = 0.1
DIGITS = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
NUMBER_WORD = re.compile(r"[a-z]+(?:-[a-z]+)?")
CAPITALISED = re.compile(r"\b[A-Z][A-Za-z'’-]*")
NEGATION_WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")
UNITS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
SCALES = {
    "hundred": 100,
    "thousand": 1_000,
    "million": 1_000_000,
    "billion": 1_000_000_000,
}
NUMBER_WORDS = frozenset(UNITS) | frozenset(TENS) | frozenset(SCALES)
NEGATIONS = frozenset(
    {"not", "no", "never", "none", "nobody", "nothing", "nowhere", "neither", "nor"}
)
STOP_CAPS = frozenset(
    "A An And As At But By For From He Her Here His How I If In It Its Just Let "
    "My No Not Now Of On Only Or Our She So Still That The Their Then There These "
    "They This Those To We What When Where Which While Who Why With You Your".split()
)


class Voice:
    """The one voice that words the opening line, the asides and the answer of a turn.

    `opening()` asks `VoiceSession` for the short line spoken at commit, from the words heard
    alone. `speak()` yields `SpokenClause`s in spoken order, the opening line first on the bridge
    lane. Each `AnswerUnit` is sent to `VoiceSession` with the words heard, the clauses already
    spoken and the current voice lines, and the worded sentence is yielded on the answer lane.
    Each `ThinkingParagraph` feeds `AsideGate`; when `FloorClock` releases a due aside, the voice
    words it from the excerpt, and the aside is yielded on the answer lane. A request for more
    time plays in place of an aside after `wait_after_s`. The first answer unit ends the
    narration, dropping a held aside and interrupting the aside being worded.

    A sentence that meets a query failure, an empty reply or `<|nothing|>` is asked again, `retries`
    times with a doubling backoff. Before the sentence is spoken it is checked against the mind's
    numbers, capitalised names and negations; a wording that changes one is asked again with the
    missing items named, and a second changed wording is spoken with both texts logged. When every
    attempt meets a connection, timeout or API failure, the voice speaks the next
    `connection_line` and ends the answer.

    The session stays open across turns. Its history holds the words heard, the opener, the
    mind's input and every clause the voice said. At the configured context it hands over to a
    session seeded with a summary and the most recent lines word for word.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: VoiceConfig,
        validator: "AsideValidator",
        style: Callable[[], Awaitable[str]],
        playing: Callable[[], bool],
        prompt: Path,
        cwd: Path,
        owner: str,
        summarizer: "ConversationSummarizer",
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._session = VoiceSession(
            gateway,
            config,
            prompt,
            cwd,
            style,
            summarizer,
            owner,
        )
        self._config = config
        self._validator = validator
        self._style = style
        self._playing = playing
        self._owner = owner
        self._now = now
        self._sleep = sleep
        self._humour: list[HumourType] = []
        self._connection_trouble = False
        self._line_index = 0
        self._unspoken: list[str] = []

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
        self._session.remember(f"[spoken] {line}")
        return line

    async def start(self):
        """Connects the voice session, leaving it closed while usage is spent."""
        await self._session.start()

    async def close(self):
        """Disconnects the voice session."""
        await self._session.close()

    async def opening(self, heard: str) -> str:
        """Returns the short line spoken at commit from `heard`, empty when none is worded.

        Args:
            heard: The owner's words as the turn was committed.

        Returns:
            The opening line, or an empty string when usage is spent, the query fails or the
            voice replies with nothing.
        """
        if not self._session.available:
            return ""
        try:
            prompt = opening_prompt(heard, await self._style(), self._owner)
            reply, _ = clean(await self._session.word(prompt))
        except UsagePausedError:
            logger.info("Voice opening skipped: usage paused")
            return ""
        except BudgetSpentError as error:
            logger.warning("Voice opening skipped: {}", error)
            return ""
        except ConnectionTroubleError as error:
            logger.warning("Voice opening failed: {}", error)
            return ""
        except Exception:
            logger.exception("Voice opening failed")
            return ""
        reply = reply.strip()
        if not reply or reply == NOTHING:
            logger.info("Voice opening: the line stays unsaid")
            return ""
        logger.info("Voice opening: {!r}", reply)
        return reply

    async def speak(
        self, opener: str | None, heard: str, mind_events: AsyncIterator[MindEvent]
    ) -> AsyncIterator[SpokenClause]:
        """Yields the turn's clauses in spoken order, the opening line first.

        Args:
            opener: The opening line `opening()` worded, or None without one.
            heard: The owner's words being answered.
            mind_events: The mind's answer sentences and thinking paragraphs.

        Yields:
            The opening line, the asides and the worded answer sentences.
        """
        spoken: list[str] = []
        self._humour = []
        self._connection_trouble = False
        if opener:
            spoken.append(opener)
            yield SpokenClause(text=opener, lane="bridge", opener=True)
        queue: asyncio.Queue[object] = asyncio.Queue()
        reader = asyncio.create_task(_read(mind_events, queue))
        gate = AsideGate(self._config)
        clock = FloorClock(self._config, self._playing, self._now())
        held: str | None = None
        phrasing: asyncio.Task[None] | None = None
        narrating = self._config.enabled
        waited = False
        first_excerpt = True
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), TICK_S)
                except TimeoutError:
                    item = None
                if item is END:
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
                        clause = await self._answer_clause(heard, item.text)
                        if clause is not None:
                            spoken.append(clause)
                            yield SpokenClause(text=clause, lane="answer")
                            if self._connection_trouble:
                                break
                    case ThinkingParagraph():
                        if narrating:
                            gate.add(item.text)
                    case Aside():
                        if narrating:
                            phrasing, held = None, item.text or None
                    case BaseException():
                        raise item
                if not narrating:
                    continue
                if held is not None and clock.releases(now, first=not spoken):
                    logger.info("Voice aside at {!r}", held)
                    clock.spoke(now)
                    spoken.append(held)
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
                        phrasing = asyncio.create_task(
                            self._phrase(heard, request, spoken, queue)
                        )
        finally:
            if phrasing is not None:
                await self._stop_phrasing(phrasing)
            if not reader.done():
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)

    async def _answer_clause(self, heard: str, unit: str) -> str | None:
        if not self._session.available:
            reply = self._session.refusal
            self._session.remember(f"[spoken] {reply}")
            return reply
        style = await self._style()
        prompt = answer_prompt(heard, unit, style, self._owner)
        reply = await self._worded(unit, prompt)
        if self._connection_trouble or reply is None:
            return reply
        missing = _missing(unit, reply)
        if not missing:
            return reply
        logger.warning("Voice changed the answer sentence, missing {}: {!r}", missing, reply)
        retry = answer_prompt(heard, unit, style, self._owner, missing)
        second = await self._worded(unit, retry)
        if self._connection_trouble or second is None:
            return second
        remaining = _missing(unit, second)
        if remaining:
            logger.warning(
                "Voice speaks the changed sentence after its retry, original {!r}, spoken {!r}",
                unit,
                second,
            )
        return second

    async def _worded(self, unit: str, prompt: str) -> str | None:
        """Returns the worded sentence, before the retries or the connection line."""
        attempts = self._config.retries + 1
        connection_failures = 0
        for attempt in range(attempts):
            if not self._session.available:
                reply = self._session.refusal
                self._session.remember(f"[spoken] {reply}")
                return reply
            try:
                reply, humour = clean(await self._session.word(prompt))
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
                if reply == NOTHING:
                    logger.info("Voice leaves the answer sentence unsaid: {!r}", unit)
                    return None
                if reply:
                    self._humour += humour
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
            return self.connection_line()
        logger.warning("Voice could not speak the answer sentence: {!r}", unit)
        return None

    def _next_connection_line(self) -> str:
        lines = self._config.connection_line
        self._line_index += 1
        return lines[(self._line_index - 1) % len(lines)].format(owner=self._owner)

    async def _phrase(
        self, heard: str, excerpt: str, spoken: list[str], queue: asyncio.Queue[object]
    ):
        text = ""
        try:
            prompt = aside_prompt(heard, excerpt, await self._style(), self._owner)
            reply, humour = clean(await self._session.word(prompt))
            self._humour += humour
            if excerpt:
                text = self._validator.speakable(reply, spoken) or reply
                valid = bool(text) and self._validator.valid(text, spoken)
            else:
                text = reply
                valid = bool(text) and self._validator.valid_request(text)
            logger.info("Voice {}: {!r}", "aside" if excerpt else "wait request", text)
            if not valid:
                text = ""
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
            queue.put_nowait(event)
    except Exception as error:
        queue.put_nowait(error)
    finally:
        queue.put_nowait(END)


def _missing(unit: str, spoken: str) -> list[str]:
    """Returns the numbers, names and negations of `unit` that `spoken` changed."""
    missing: list[str] = []
    pairs = (
        (_numbers(unit) - _numbers(spoken), "number"),
        (_numbers(spoken) - _numbers(unit), "added number"),
        (_names(unit) - _names(spoken), "name"),
        (_names(spoken) - _names(unit), "added name"),
        (_negations(unit) - _negations(spoken), "negation"),
        (_negations(spoken) - _negations(unit), "added negation"),
    )
    for counts, label in pairs:
        for item, count in sorted(counts.items()):
            missing.extend([f"{item} ({label})"] * count)
    return missing


def _numbers(text: str) -> Counter[str]:
    """Returns the values of the numbers of `text` in digit form."""
    counts: Counter[str] = Counter()
    for token in DIGITS.findall(text):
        form = _number_form(token)
        if form is not None:
            counts[form] += 1
    lower = text.lower()
    matches = list(NUMBER_WORD.finditer(lower))
    index = 0
    while index < len(matches):
        if not _is_number_word(matches[index].group()):
            index += 1
            continue
        run = [matches[index].group()]
        cursor = index + 1
        while cursor < len(matches):
            gap = lower[matches[cursor - 1].end() : matches[cursor].start()]
            if gap.strip() or not _is_number_word(matches[cursor].group()):
                break
            run.append(matches[cursor].group())
            cursor += 1
        value = _number_value(run)
        if value is not None:
            counts[str(value)] += 1
        index = cursor
    return counts


def _is_number_word(word: str) -> bool:
    return word in NUMBER_WORDS or _small_value(word) is not None


def _number_form(token: str) -> str | None:
    """Returns the value of `token` in digit form."""
    try:
        number = float(token.rstrip("%").replace(",", ""))
    except ValueError:
        return None
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _number_value(words: list[str]) -> int | None:
    values = [0 if word in SCALES else _small_value(word) for word in words]
    if any(value is None for value in values):
        return None
    small = [value for value in values if value is not None]
    if len(small) == 2 and all(10 <= value <= 99 for value in small):
        return small[0] * 100 + small[1]
    total = 0
    current = 0
    for word, value in zip(words, small, strict=True):
        if word in SCALES:
            current = max(current, 1) * SCALES[word]
            if SCALES[word] >= 1_000:
                total += current
                current = 0
        else:
            current += value
    return total + current


def _small_value(word: str) -> int | None:
    if word in UNITS:
        return UNITS[word]
    if word in TENS:
        return TENS[word]
    first, separator, second = word.partition("-")
    if separator and first in TENS and second in UNITS and UNITS[second] < 10:
        return TENS[first] + UNITS[second]
    return None


def _names(text: str) -> Counter[str]:
    """Returns the capitalised words inside sentences, sentence openers aside."""
    counts: Counter[str] = Counter()
    for match in CAPITALISED.finditer(text):
        if _starts_sentence(text, match.start()):
            continue
        name = match.group()
        if name.endswith(("'s", "’s")):
            name = name[:-2]
        elif name.endswith(("'", "’")):
            name = name[:-1]
        if len(name) >= 2 and name not in STOP_CAPS:
            counts[name] += 1
    return counts


def _starts_sentence(text: str, start: int) -> bool:
    """Returns whether `start` follows a sentence boundary and no word since."""
    for index in range(start - 1, -1, -1):
        character = text[index]
        if character in ".!?…\n":
            return True
        if character.isalnum():
            return False
    return True


def _negations(text: str) -> Counter[str]:
    """Returns the negations of `text`, every `n't` form counted as `not`."""
    counts: Counter[str] = Counter()
    for word in NEGATION_WORD.findall(text.lower().replace("’", "'")):
        if word in NEGATIONS:
            counts[word] += 1
        elif word == "cannot" or word.endswith("n't"):
            counts["not"] += 1
    return counts
