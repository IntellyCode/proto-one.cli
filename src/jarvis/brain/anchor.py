import asyncio
import time
from collections.abc import Coroutine
from functools import partial
from typing import Any

from loguru import logger

from jarvis.brain.responder_session import ResponderSession

ATTEMPTS = 2
"""The forks one rewind tries before the conversation moves to a fresh session."""


class Anchor:
    """The point after the last thing that stands in System 1's session, and the fork waiting there.

    A query the owner has no committed answer to, a draft of his words or the turn about the
    notices, is held: `hold` records the session it went to and the point before it. The anchor
    holds nothing once all the session carries stands. Beside the point it keeps the words of the
    owner's drafts, which outlive a rewind: `texts`, the message parts his next draft repeats,
    and the conversation's lines of those words, handed out by `settle` once they stand or by
    `forget` when he drops them.

    A fork opened at the point ahead of its use is the waiting fork. An unused one is closed and
    its transcript deleted.
    """

    def __init__(self):
        self.texts: list[str] = []
        self.session_id: str | None = None
        self.point: tuple[str, str] | None = None
        self.mark = 0
        self.said_ids: list[str] = []
        self._speech: list[str] = []
        self._caught_up: list[str] = []
        self._opening: asyncio.Task[ResponderSession] | None = None
        self._at: tuple[str, tuple[str, str]] | None = None
        self._closing: set[asyncio.Task[None]] = set()

    def hold(self, session: ResponderSession, mark: int, said_ids: list[str]):
        """Records a query about to go to `session`.

        `mark` is the speech ledger's mark ahead of its lines and `said_ids` are the turns whose
        `[Said aloud]` lines it carries.
        """
        self.session_id, self.point = session.session_id, session.point
        self.mark, self.said_ids = mark, said_ids

    def add(self, text: str, speech: list[str], caught_up: list[str]):
        """Keeps the words of one draft.

        `text` is the draft's own message, `speech` the conversation lines of its words and
        `caught_up` the catch-up lines the message opens with.
        """
        self.texts.append(text)
        self._speech.extend(speech)
        self._caught_up.extend(caught_up)

    def holds(self, session: ResponderSession) -> bool:
        """Returns whether `session` carries a query that does not stand."""
        return self.session_id == session.session_id

    def settle(self) -> list[str]:
        """Lets all the session carries stand; returns the lines of the held words."""
        speech, self._speech = self._speech, []
        self.texts, self._caught_up = [], []
        self.lose("the reply stands")
        return speech

    def forget(self) -> list[str]:
        """Drops the held words; returns the catch-up lines their messages opened with."""
        caught_up, self._caught_up = self._caught_up, []
        self.texts, self._speech = [], []
        return caught_up

    def lose(self, reason: str):
        """Releases the held query, whose session stands or is gone, and the waiting fork."""
        self.session_id, self.point, self.said_ids = None, None, []
        self._discard(reason)

    @property
    def waiting(self) -> bool:
        """Returns whether a fork waits."""
        return self._opening is not None

    def prepare(self, session: ResponderSession):
        """Opens the fork of `session` at the held point ahead of the rewind that uses it."""
        if self.holds(session) and self.point is not None:
            self._open(session, self.point)

    async def take(
        self, session: ResponderSession, point: tuple[str, str]
    ) -> ResponderSession | None:
        """Returns a fork of `session` at `point` and gives it up, or None when none opens.

        The waiting fork at that point serves; a fork that fails is tried once more.
        """
        for _ in range(ATTEMPTS):
            self._open(session, point)
            opening, self._opening = self._opening, None
            try:
                return await opening
            except Exception as error:
                logger.warning("Session fork failed to open: {}", error)
        return None

    def retire(self, session: ResponderSession, keep_transcript: bool = False):
        """Closes `session` in the background; its transcript goes unless `keep_transcript`."""
        self._spawn(self._close(session, keep_transcript))

    async def close(self):
        """Discards the waiting fork and waits for every background close."""
        self._discard("the responder closes")
        await asyncio.gather(*list(self._closing), return_exceptions=True)

    def _open(self, session: ResponderSession, point: tuple[str, str]):
        place = (session.session_id, point)
        if self._opening is not None and self._at == place:
            return
        self._discard("the anchor moved")
        self._at = place
        self._opening = asyncio.create_task(self._connect(partial(session.fork, point), point))

    async def _connect(
        self, connect: partial[Coroutine[Any, Any, ResponderSession]], point: tuple[str, str]
    ) -> ResponderSession:
        started_ts = time.monotonic()
        session = await connect()
        logger.debug(
            "Session fork ready: anchor={} session={} took_s={:.2f}",
            point[1],
            session.session_id,
            time.monotonic() - started_ts,
        )
        return session

    def _discard(self, reason: str):
        opening, self._opening = self._opening, None
        if opening is None:
            return
        logger.debug("Session fork discarded: reason={!r}", reason)
        self._spawn(self._drop(opening))

    def _spawn(self, work: Coroutine[Any, Any, None]):
        task = asyncio.create_task(work)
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
