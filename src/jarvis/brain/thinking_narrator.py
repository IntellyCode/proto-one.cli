import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.brain.aside import Aside
from jarvis.brain.aside_gate import AsideGate
from jarvis.brain.aside_validator import AsideValidator
from jarvis.brain.floor_clock import FloorClock
from jarvis.config.narrator_config import NarratorConfig
from jarvis.ids import new_id
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted

MindEvent = TextDelta | ThinkingStarted | ThinkingDelta
END = object()
SKIP = "SKIP"
TICK_S = 0.1


class ThinkingNarrator:
    """Jarvis's thought begun aloud while the mind thinks, from its first thinking to its answer.

    `narrate()` relays one reply of the mind and inserts the asides. The mind's events are read
    by a task of their own, and a tick every 100 ms keeps the floor clock running while the mind
    is silent. The first thinking block takes the waiting Haiku session (role `bridge`, effort
    low, thinking disabled, `max_turns=1`, a cap of `max_budget_usd`) for the turn and connects
    the next one in the background; only a reply that thinks is narrated. Each excerpt
    `AsideGate` hands out is phrased by that session, ahead of time, as Jarvis speaking to the
    owner about the subject, from what the owner said, the lines already said aloud and the
    excerpt; a valid aside is held until `FloorClock` releases it. Once the clock's wait is due
    with no answer, one request for more time is phrased and held the same way, in place of the
    next aside. Every request carries Jarvis's current voice lines from `voice`. An aside too
    long to speak is cut to its first clause `AsideValidator.speakable` accepts. A reply of
    `SKIP`, or one `AsideValidator` rejects, leaves the window silent.

    The first answer text ends the narration: a held or half-phrased line is dropped and the
    session closes in the background. Each line is logged with its excerpt size, request and
    ready times, and its release or drop; each turn logs its thinking deltas and characters.

    When the relay ends while the mind's events are still being read, `interrupt` stops the
    mind's query and the reading finishes before the relay closes.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: NarratorConfig,
        validator: AsideValidator,
        voice: Callable[[], Awaitable[str]],
        playing: Callable[[], bool],
        prompt: Path,
        cwd: Path,
        owner: str,
    ):
        self._gateway = gateway
        self._config = config
        self._validator = validator
        self._voice = voice
        self._playing = playing
        self._prompt = prompt
        self._cwd = cwd
        self._owner = owner
        self._spare: asyncio.Task[SdkSession] | None = None

    def start(self):
        """Connects the session of the first narrated turn in the background, when enabled."""
        if self._config.enabled:
            self._spare = asyncio.create_task(self._open())

    async def close(self):
        """Closes the waiting session, logging a failure."""
        spare, self._spare = self._spare, None
        if spare is None:
            return
        try:
            await (await spare).close()
        except Exception:
            logger.exception("Narrator session close failed")

    async def narrate(
        self,
        question: str | None,
        said: list[str],
        events: AsyncIterator[MindEvent],
        interrupt: Callable[[], Awaitable[None]],
    ) -> AsyncIterator[TextDelta | Aside]:
        """Yields the mind's answer text with the asides spoken over its thinking.

        Args:
            question: What the owner said; None relays the answer without asides.
            said: The lines already said aloud for this turn.
            events: The mind's events of one reply.
            interrupt: Stops the mind's query.

        Yields:
            Each spoken `Aside`, then the answer's `TextDelta`s.
        """
        queue: asyncio.Queue[object] = asyncio.Queue()
        reader = asyncio.create_task(_read(events, queue))
        narrating = question is not None and self._config.enabled
        turn_ts = time.monotonic()
        gate = AsideGate(self._config)
        clock = FloorClock(self._config, self._playing, turn_ts)
        spoken = list(said)
        session: asyncio.Task[SdkSession] | None = None
        phrasing: asyncio.Task[None] | None = None
        held: str | None = None
        waited = False
        stopping: asyncio.Task[None] | None = None
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), TICK_S)
                except TimeoutError:
                    item = None
                if item is END:
                    break
                now = time.monotonic()
                clock.watch(now)
                match item:
                    case TextDelta():
                        if stopping is None:
                            if session is not None:
                                logger.info(
                                    "Mind answers at {:.2f} s after {} asides, {} thinking "
                                    "deltas, {} chars{}",
                                    now - turn_ts,
                                    len(spoken) - len(said),
                                    gate.deltas,
                                    gate.chars,
                                    ", a held line dropped" if held else "",
                                )
                            narrating, held = False, None
                            stopping = asyncio.create_task(self._stop(session, phrasing))
                        yield item
                    case ThinkingStarted() if narrating and session is None:
                        logger.info("Mind thinks at {:.2f} s", now - turn_ts)
                        session = self._take()
                    case ThinkingDelta():
                        gate.add(item.text)
                    case Aside():
                        phrasing, held = None, item.text or None
                    case BaseException():
                        raise item
                if not narrating or session is None:
                    continue
                if held is not None and clock.releases(now):
                    logger.info("Aside released at {:.2f} s: {!r}", now - turn_ts, held)
                    clock.spoke(now)
                    spoken.append(held)
                    yield Aside(text=held)
                    held = None
                if held is None and phrasing is None:
                    request = None
                    if not waited and clock.wait_due(now):
                        waited, request = True, ""
                    elif (excerpt := gate.take()) is not None:
                        request = excerpt
                    if request is not None:
                        phrasing = asyncio.create_task(
                            self._phrase(session, question, request, list(spoken), queue, turn_ts)
                        )
        finally:
            await (stopping or self._stop(session, phrasing))
            if not reader.done():
                await interrupt()
                await reader

    async def _phrase(
        self,
        session: asyncio.Task[SdkSession],
        question: str,
        excerpt: str,
        spoken: list[str],
        queue: asyncio.Queue[object],
        turn_ts: float,
    ):
        text = ""
        try:
            asked = time.monotonic()
            voice = await self._voice()
            client = await session
            parts: list[str] = []
            finished = False
            async for message in client.ask(self._render(question, excerpt, spoken, voice)):
                match message:
                    case TextDelta():
                        parts.append(message.text)
                    case RunResult():
                        finished = True
            text = _clean("".join(parts))
            if excerpt and finished and text != SKIP:
                text = self._validator.speakable(text, spoken) or text
                valid = self._validator.valid(text, spoken)
            else:
                valid = finished and text != SKIP and self._validator.valid_request(text)
            logger.info(
                "{} over {} thinking chars asked at {:.2f} s, {} after {:.2f} s: {!r}",
                "Aside" if excerpt else "Wait request",
                len(excerpt),
                asked - turn_ts,
                "held" if valid else "rejected" if finished else "cut by the answer",
                time.monotonic() - asked,
                text,
            )
            if not valid:
                text = ""
        except Exception:
            logger.exception("Narrator aside failed")
            text = ""
        queue.put_nowait(Aside(text=text))

    async def _stop(
        self, session: asyncio.Task[SdkSession] | None, phrasing: asyncio.Task[None] | None
    ):
        if session is None:
            return
        try:
            client = await session
        except Exception:
            logger.exception("Narrator session failed to open")
            return
        try:
            if phrasing is not None and not phrasing.done():
                await client.interrupt()
                await phrasing
        except Exception:
            logger.exception("Narrator interrupt failed")
        try:
            await client.close()
        except Exception:
            logger.exception("Narrator session close failed")

    def _take(self) -> asyncio.Task[SdkSession]:
        session = self._spare or asyncio.create_task(self._open())
        self._spare = asyncio.create_task(self._open())
        return session

    async def _open(self) -> SdkSession:
        self._cwd.mkdir(parents=True, exist_ok=True)
        return await self._gateway.open(
            "bridge",
            "low",
            new_id("narrator"),
            system_prompt=self._prompt,
            cwd=self._cwd,
            max_turns=1,
            max_budget_usd=self._config.max_budget_usd,
            partial=True,
            thinking="disabled",
            stateless=True,
        )

    def _render(self, question: str, excerpt: str, spoken: list[str], voice: str) -> str:
        lines = [
            f"How you talk now:\n{voice}",
            f'{self._owner} said to you: "{question}"',
            f"Said aloud so far: {' | '.join(spoken) if spoken else 'nothing yet'}",
        ]
        if excerpt:
            lines.append(f"What you are thinking now:\n{excerpt}")
        else:
            lines.append(
                f"You have been thinking a while and your answer is not ready. Ask {self._owner} "
                "for a little more time, in a few words, in your own way."
            )
        return "\n".join(lines)


async def _read(events: AsyncIterator[MindEvent], queue: asyncio.Queue[object]):
    try:
        async for event in events:
            queue.put_nowait(event)
    except Exception as error:
        queue.put_nowait(error)
    finally:
        queue.put_nowait(END)


def _clean(text: str) -> str:
    text = " ".join(text.split()).strip("\"“”'")
    if text and text != SKIP and text[-1] not in ".!?…":
        text += "."
    return text
