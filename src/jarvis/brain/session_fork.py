import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.brain.reply import Reply
from jarvis.brain.responder_session import ResponderSession


class SessionFork:
    """The speculative fork of System 1's session for one reply the owner has not heard.

    `open(reply, connect)` starts opening the fork of `reply` through `connect` and leaves a fork
    already opening for `reply` in place; a fork of another reply is discarded first. `take(reply)`
    returns the fork's session when it is open and belongs to `reply`, and hands the session over
    to the caller; a fork of another reply, one still opening and one that failed are discarded,
    and `take` returns None. `ready(reply)` waits while the fork of `reply` opens, then behaves as
    `take`. `opening` is True while a fork is held, still opening or open and not yet taken.
    `discard(reason)` closes the fork in the background and deletes its transcript.
    `retire(session)` closes a session in the background and deletes its transcript, or leaves
    the transcript with `keep_transcript`; `close()` waits for every background close. Each fork
    logs at DEBUG when it opens, when it is ready, when it is used, and when it is discarded,
    with the generation id of its reply and its time since it started opening.
    """

    def __init__(self):
        self._reply: Reply | None = None
        self._opening: asyncio.Task[ResponderSession] | None = None
        self._started_ts = 0.0
        self._closing: set[asyncio.Task[None]] = set()

    def open(self, reply: Reply, connect: Callable[[], Awaitable[ResponderSession]]):
        """Starts the fork of `reply` through `connect` unless one for `reply` exists."""
        if self._reply is reply:
            return
        self.discard("a newer reply waits")
        self._reply = reply
        self._started_ts = time.monotonic()
        self._opening = asyncio.create_task(self._connect(connect, reply.gen, self._started_ts))
        logger.debug(
            "Session fork opens: gen={} anchor={}",
            reply.gen,
            None if reply.anchor is None else reply.anchor[1],
        )

    @property
    def opening(self) -> bool:
        """Returns whether a fork is held: still opening, or open and not yet taken."""
        return self._opening is not None

    async def ready(self, reply: Reply) -> ResponderSession | None:
        """Waits while the fork of `reply` opens, then returns it as `take` does."""
        opening = self._opening
        if opening is not None and self._reply is reply:
            await asyncio.wait([opening])
        return self.take(reply)

    def take(self, reply: Reply) -> ResponderSession | None:
        """Returns the open fork of `reply` and gives it up; returns None when none is ready."""
        opening = self._opening
        if opening is None:
            return None
        if self._reply is not reply:
            self.discard("its reply is gone")
            return None
        if not opening.done() or opening.cancelled() or opening.exception() is not None:
            self.discard("it was not ready")
            return None
        self._reply, self._opening = None, None
        session = opening.result()
        logger.debug(
            "Session fork used: gen={} session={} took_s={:.2f}",
            reply.gen,
            session.session_id,
            time.monotonic() - self._started_ts,
        )
        return session

    def discard(self, reason: str):
        """Closes the fork, if one exists, in the background."""
        opening = self._opening
        if opening is None:
            return
        reply = self._reply
        self._reply, self._opening = None, None
        logger.debug(
            "Session fork discarded: gen={} reason={!r} age_s={:.2f}",
            None if reply is None else reply.gen,
            reason,
            time.monotonic() - self._started_ts,
        )
        self._spawn(self._drop(opening))

    def retire(self, session: ResponderSession, keep_transcript: bool = False):
        """Closes `session` in the background; its transcript goes unless `keep_transcript`."""
        self._spawn(self._close(session, keep_transcript))

    async def close(self):
        """Discards the fork and waits for every background close."""
        self.discard("the responder closes")
        await asyncio.gather(*list(self._closing), return_exceptions=True)

    async def _connect(
        self, connect: Callable[[], Awaitable[ResponderSession]], gen: str, started_ts: float
    ) -> ResponderSession:
        try:
            session = await connect()
        except Exception as error:
            logger.warning("Session fork failed to open: {}", error)
            raise
        logger.debug(
            "Session fork ready: gen={} session={} took_s={:.2f}",
            gen,
            session.session_id,
            time.monotonic() - started_ts,
        )
        return session

    def _spawn(self, work: Awaitable[None]):
        task = asyncio.ensure_future(work)
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    async def _drop(self, opening: asyncio.Task[ResponderSession]):
        await asyncio.gather(opening, return_exceptions=True)
        if not opening.cancelled() and opening.exception() is None:
            await self._close(opening.result())

    async def _close(self, session: ResponderSession, keep_transcript: bool = False):
        try:
            await (session.close() if keep_transcript else session.discard())
        except Exception:
            logger.exception("Closing a responder session failed")
