import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger
from rapidfuzz.distance import Levenshtein

from jarvis.brain.bridge_validator import BridgeValidator
from jarvis.brain.floor_line import FloorLine
from jarvis.config.bridge_config import BridgeConfig
from jarvis.contracts import BridgeSnapshot
from jarvis.ids import new_id
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta

WORD = re.compile(r"[a-z0-9']+")
FIRST_SENTENCE = re.compile(r"[^.!?]*[.!?]?")
LOST = (
    "Your deeper thinking lost its thread on this before it could answer. Reply in lane "
    '"social": tell {owner} so in a few words, in your own voice, and ask them to say it again.'
)


class BridgeGenerator:
    """The fast voice: one Haiku call per snapshot routes the turn and phrases its first line.

    Each query returns a `FloorLine` as JSON: lane `social` with the whole reply to a greeting or
    short social turn, or lane `mind` with a line that takes the floor while the mind answers.
    A reply that fails to parse reads as `mind` with no line; a line `BridgeValidator` rejects
    gives way to its first sentence when that passes, and is dropped otherwise. Every request
    carries Jarvis's current voice lines from `voice`.

    One stateless single-turn Haiku session serves the queries, one at a time under a lock, and
    each query carries a serial number fixed before its task starts, so the queries behave the
    same under eager and lazy task factories: a new prefetch waits for the running one, which
    stores its line, and a prefetch superseded while it waits is skipped; the fresh query of
    `take()` interrupts the running one. After `recycle_after` queries a fresh session opens in
    the background and replaces the old one before the next query, and the old one closes in
    the background. A spare that fails to open is logged, and the old session serves the next
    query while another spare opens. A prefetch that fails is logged once and discarded.

    `take(snapshot)` hands out the line for the owner's final words in `snapshot`: the prepared
    line when the words it was phrased from differ from the final words by at most `cover_slack`
    word edits, capped at a quarter of the final words for a floor-taking line and at zero for a
    social reply, else the running prefetch when it does once it finishes, else the line of a
    fresh query on the final words; past `take_deadline_s` the turn goes on without a line. A
    missing or rejected line is logged at WARNING.
    `answered(line)` tells whether a taken line is the whole social reply.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: BridgeConfig,
        validator: BridgeValidator,
        voice: Callable[[], Awaitable[str]],
        prompt: Path,
        cwd: Path,
        owner: str,
    ):
        self._gateway = gateway
        self._config = config
        self._validator = validator
        self._voice = voice
        self._prompt = prompt
        self._cwd = cwd
        self._owner = owner
        self._session: SdkSession | None = None
        self._opening: asyncio.Task[SdkSession] | None = None
        self._spare: asyncio.Task[SdkSession] | None = None
        self._retiring: asyncio.Task[None] | None = None
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._serial = 0
        self._dropped = 0
        self._asked: list[str] = []
        self._queries = 0
        self._ready: tuple[list[str], FloorLine] | None = None
        self._social: str | None = None

    async def start(self):
        """Opens the bridge session."""
        await self._connected()

    async def _connected(self) -> SdkSession:
        """Returns the bridge session, opening it on first use with one in-flight open."""
        if self._session is None:
            self._cwd.mkdir(parents=True, exist_ok=True)
            if self._opening is None:
                self._opening = asyncio.create_task(self._open())
            try:
                self._session = await self._opening
            finally:
                self._opening = None
        return self._session

    async def close(self):
        """Cancels a running prefetch and closes every session it owns, logging each failure."""
        try:
            await self.cancel()
        except Exception:
            logger.exception("Bridge prefetch cancel failed")
        if self._opening is not None:
            opening, self._opening = self._opening, None
            opening.cancel()
            try:
                await opening
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Bridge opening session failed")
        if self._spare is not None:
            spare, self._spare = self._spare, None
            try:
                await (await spare).close()
            except Exception:
                logger.exception("Bridge spare session failed")
        if self._retiring is not None:
            await self._retiring
        if self._session is not None:
            session, self._session = self._session, None
            try:
                await session.close()
            except Exception:
                logger.exception("Bridge session close failed")

    def prefetch(self, snapshot: BridgeSnapshot):
        """Starts preparing the line for `snapshot` once the running prefetch ends.

        A prefetch holds while the running query's words already cover the offered words within
        the edit slack.
        """
        offered = _words(snapshot.partial_text)
        if (
            self._task is not None
            and not self._task.done()
            and _covers(self._asked, offered, self._slack(offered))
        ):
            return
        self._start(snapshot, False)

    async def take(self, snapshot: BridgeSnapshot) -> str | None:
        """Returns the line for the owner's final words in `snapshot`, or None without one.

        The prepared line is cleared either way.
        """
        deadline = time.monotonic() + self._config.take_deadline_s
        heard = _words(snapshot.partial_text)
        ready = self._ready
        source = "prepared"
        if ready is None or not self._fits(ready, heard):
            running = self._task is not None and not self._task.done()
            covered = _covers(self._asked, heard, self._slack(heard))
            source = "running" if running and covered else "fresh"
            if source == "running":
                if not await self._within(deadline):
                    return None
                ready = self._ready
                if self._task is None:
                    return None
            if ready is None or not self._fits(ready, heard):
                source = "fresh"
                self._start(snapshot, True)
                if not await self._within(deadline):
                    return None
                ready = self._ready
        self._ready = None
        if ready is None or not self._fits(ready, heard):
            logger.warning("Bridge take from the {} query: no line", source)
            return None
        line = ready[1]
        self._social = line.say if line.lane == "social" else None
        logger.debug("Bridge take from the {} query: {} {!r}", source, line.lane, line.say)
        return line.say

    async def lost(self, snapshot: BridgeSnapshot) -> str | None:
        """Returns a line in Jarvis's voice saying it lost its thread on `snapshot`, or None.

        The query interrupts a running prefetch and has twice the take deadline; only a reply
        in lane `social` counts.
        """
        self._start(snapshot, True, LOST)
        if not await self._within(time.monotonic() + 2 * self._config.take_deadline_s):
            return None
        ready, self._ready = self._ready, None
        if ready is None or ready[1].lane != "social":
            logger.warning("Bridge lost-thread line missing: {!r}", ready)
            return None
        return ready[1].say

    def answered(self, line: str | None) -> bool:
        """Returns whether `line`, a taken line, is the whole reply to a social turn."""
        return line is not None and line == self._social

    async def cancel(self):
        """Interrupts a running prefetch and discards its line."""
        task, self._task = self._task, None
        self._dropped = self._serial
        if task is not None:
            if not task.done():
                await self._session.interrupt()
            await task
        self._ready = None

    async def _within(self, deadline: float) -> bool:
        try:
            await asyncio.wait_for(asyncio.shield(self._task), deadline - time.monotonic())
        except TimeoutError:
            logger.warning("Bridge take passed its {} s deadline", self._config.take_deadline_s)
            return False
        return True

    def _start(self, snapshot: BridgeSnapshot, cut: bool, note: str | None = None):
        self._asked = _words(snapshot.partial_text)
        self._serial += 1
        self._task = asyncio.create_task(self._prefetch(snapshot, self._serial, cut, note))

    def _fits(self, ready: tuple[list[str], FloorLine], heard: list[str]) -> bool:
        slack = self._slack(heard) if ready[1].lane == "mind" else 0
        return _covers(ready[0], heard, slack)

    def _slack(self, heard: list[str]) -> int:
        return min(self._config.cover_slack, len(heard) // 4)

    async def _prefetch(self, snapshot: BridgeSnapshot, serial: int, cut: bool, note: str | None):
        try:
            await self._query(snapshot, serial, cut, note)
        except Exception:
            logger.exception("Bridge prefetch failed")

    async def _query(self, snapshot: BridgeSnapshot, serial: int, cut: bool, note: str | None):
        session = await self._connected()
        if cut and self._lock.locked():
            await session.interrupt()
        async with self._lock:
            if serial != self._serial or serial <= self._dropped:
                return
            if self._spare is not None and self._spare.done():
                spare, self._spare = self._spare, None
                if spare.exception() is not None:
                    logger.opt(exception=spare.exception()).error("Bridge spare session failed")
                else:
                    stale, self._session, self._queries = self._session, spare.result(), 0
                    self._retiring = asyncio.create_task(_retire(stale))
            session = self._session
            logger.debug("Bridge query on {} words", len(snapshot.partial_text.split()))
            prompt = _render(snapshot, await self._voice(), self._owner, note)
            parts = [
                message.text
                async for message in session.ask(prompt)
                if isinstance(message, TextDelta)
            ]
            self._queries += 1
            if self._queries >= self._config.recycle_after and self._spare is None:
                self._spare = asyncio.create_task(self._open())
        if serial <= self._dropped:
            return
        line = self._line("".join(parts))
        if line is not None:
            self._ready = (_words(snapshot.partial_text), line)

    def _line(self, text: str) -> FloorLine | None:
        try:
            line = JsonReply.parse(text, FloorLine)
        except ValueError:
            logger.warning("Bridge reply is no floor line, read as mind: {!r}", text[:200])
            return None
        say = " ".join(line.say.split()).strip("\"“”")
        check = self._validator.valid_reply if line.lane == "social" else self._validator.valid
        for candidate in (say, FIRST_SENTENCE.match(say).group(0).strip()):
            if check(candidate):
                return line.model_copy(update={"say": candidate})
        logger.warning("Bridge {} line rejected: {!r}", line.lane, say)
        return None

    async def _open(self) -> SdkSession:
        return await self._gateway.open(
            "bridge",
            "low",
            new_id("bridge"),
            system_prompt=self._prompt,
            cwd=self._cwd,
            max_turns=1,
            partial=True,
            thinking="disabled",
            stateless=True,
        )


async def _retire(session: SdkSession):
    try:
        await session.close()
    except Exception:
        logger.exception("Bridge session close failed")


def _words(text: str) -> list[str]:
    return WORD.findall(text.lower().replace("’", "'"))


def _covers(asked: list[str], heard: list[str], slack: int) -> bool:
    return Levenshtein.distance(asked, heard, score_cutoff=slack) <= slack


def _render(snapshot: BridgeSnapshot, voice: str, owner: str, note: str | None) -> str:
    lines = [f"How Jarvis talks now:\n{voice}"]
    if snapshot.last_turns:
        lines.append("Previous turns:")
        lines += [
            f"{owner if turn.speaker == 'user' else 'Jarvis'}: {turn.text}"
            for turn in snapshot.last_turns
        ]
    lines.append(f'{owner} says to you: "{snapshot.partial_text}"')
    if note is not None:
        lines.append(note.format(owner=owner))
    lines.append("Reply with the JSON object only.")
    return "\n".join(lines)
