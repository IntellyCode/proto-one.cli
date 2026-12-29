import time

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import Notice, NoticeTold
from jarvis.memory.notice_store import NoticeStore

RETRY_S = 60.0
"""The assumed wait before Jarvis raises news by himself again after a turn that failed."""


class Notices:
    """The news System 1 has yet to hear, the one record of what it has heard.

    `run` keeps every `Notice` published on the bus from construction on, after reading the
    waiting ones of earlier runs from the store. A new key waits, stored at once; a waiting key
    takes the new text; a told key is ignored. A notice waits until `told`, which publishes one
    `NoticeTold` per notice. `due` returns the news Jarvis may raise by himself; `postpone` puts
    that off.
    """

    def __init__(self, store: NoticeStore, bus: EventBus):
        self._store = store
        self._bus = bus
        self._waiting: dict[str, Notice] = {}
        self._told: set[str] = set()
        self._posted = bus.subscribe(Notice)
        self._retry_ts = 0.0
        self._failed = False

    async def run(self):
        """Reads the stored notices, then keeps the published ones until cancelled."""
        for notice in await self._store.waiting():
            self._waiting.setdefault(notice.key, notice)
        async for notice in self._posted:
            try:
                await self.post(notice)
            except Exception:
                logger.exception("Keeping notice {} failed", notice.key)

    async def post(self, notice: Notice):
        """Stores `notice` as waiting, or gives its waiting key the new text."""
        held = self._waiting.get(notice.key)
        if notice.key in self._told or (held is not None and held.text == notice.text):
            return
        if not await self._store.post(notice):
            self._told.add(notice.key)
        elif notice.key not in self._told:
            ts = notice.ts if held is None else held.ts
            self._waiting[notice.key] = notice.model_copy(update={"ts": ts})

    def waiting(self, now: float) -> list[Notice]:
        """Returns the notices that wait at `now`, oldest first."""
        return sorted(
            (n for n in self._waiting.values() if n.expires_ts is None or n.expires_ts > now),
            key=lambda notice: notice.ts,
        )

    def due(self, now: float, failing: bool) -> list[Notice]:
        """Returns the notices Jarvis may raise by himself at `now`, for a turn he then starts.

        Args:
            now: The clock, in seconds.
            failing: Whether System 1's queries fail; news put off by a failed query is due once
                they succeed again.
        """
        if now < self._retry_ts and (failing or not self._failed):
            return []
        waiting = self.waiting(now)
        if waiting:
            self._failed = False
        return waiting

    def postpone(self, now: float, failed: bool = False):
        """Puts Jarvis's next turn `RETRY_S` past `now`, `failed` after a failed query."""
        self._retry_ts = now + RETRY_S
        self._failed = failed

    async def told(self, notices: list[Notice]):
        """Marks `notices` told."""
        keys = [notice.key for notice in notices]
        self._told.update(keys)
        for key in keys:
            self._waiting.pop(key, None)
        await self._store.told(keys)
        for notice in notices:
            logger.debug("Notice told: key={} kind={}", notice.key, notice.kind)
            self._bus.publish(NoticeTold(ts=time.time(), key=notice.key, kind=notice.kind))

    async def told_keys(self, keys: list[str]) -> set[str]:
        """Returns the keys of `keys` that are told."""
        return await self._store.told_keys(keys)
