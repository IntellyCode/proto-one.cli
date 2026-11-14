import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis.contracts import Intention
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
from jarvis.heartbeat.steer import Steer
from jarvis.heartbeat.steer_read import SteerRead
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.kv_store import KvStore

KEY = "heartbeat.steer:"
FADED = 0.125
KEPT_READS = 20
RECENT_S = 14 * 86_400.0


class Steers:
    """The life of the owner's curiosity steers.

    A steer is an intention of kind `curiosity`; its reads live in the kv store under `KEY` plus
    its id, as JSON `{"reads": [...], "total": n, "on_idea": n, "closed": null}`. Its weight is one
    half to the power of its age over `half_life_days`, at most 1. The newest `KEPT_READS` reads
    stay, with running counts of all reads and of reads on the idea. `standing()` returns the open
    steers newest first and closes each steer whose weight is below `FADED` (reason `faded`) or
    whose last `dry_reads` judged reads all came back off the idea (reason `dry`): the reason is
    stored first, then the intention closes as `done`, and a log line names the steer. `recent()`
    returns the steers closed within `RECENT_S`, latest first; one closed by `drop_intention`
    carries `dropped`. `record(intention_id, page, outcome)` appends a read, one record at a time.
    """

    def __init__(
        self,
        store: IntentionStore,
        kv: KvStore,
        half_life_days: float,
        dry_reads: int,
        clock: Callable[[], float] = time.time,
    ):
        self._store = store
        self._kv = kv
        self._half_life_days = half_life_days
        self._dry_reads = dry_reads
        self._clock = clock
        self._lock = asyncio.Lock()

    async def standing(self) -> list[Steer]:
        """Returns the open steers newest first, closing each steer that has faded or run dry."""
        now = self._clock()
        steers = []
        for intention in await self._store.curiosity():
            state = await self._state(intention.intention_id)
            reads = [SteerRead.model_validate(read) for read in state["reads"]]
            weight = self._weight(intention.created_ts, now)
            judged = [read.on_subject for read in reads if read.on_subject is not None]
            if weight < FADED:
                await self._close(intention, state, "faded", now)
                logger.info(
                    "Steer {} on {} faded after {:.1f} days",
                    intention.intention_id,
                    intention.text,
                    (now - intention.created_ts) / 86_400,
                )
            elif len(judged) >= self._dry_reads and not any(judged[-self._dry_reads:]):
                await self._close(intention, state, "dry", now)
                logger.info(
                    "Steer {} on {} ran dry after {} reads",
                    intention.intention_id,
                    intention.text,
                    len(reads),
                )
            else:
                steers.append(
                    Steer(
                        intention_id=intention.intention_id,
                        subject=intention.text,
                        created_ts=intention.created_ts,
                        weight=weight,
                        reads=reads,
                        total_reads=state["total"],
                        on_idea_reads=state["on_idea"],
                    )
                )
        return steers

    async def recent(self) -> list[Steer]:
        """Returns the steers closed within `RECENT_S`, latest first."""
        now = self._clock()
        steers = []
        for intention in await self._store.curiosity_closed_since(now - RECENT_S):
            state = await self._state(intention.intention_id)
            reads = [SteerRead.model_validate(read) for read in state["reads"]]
            closed = "dropped" if intention.status == "dropped" else state["closed"]
            steers.append(
                Steer(
                    intention_id=intention.intention_id,
                    subject=intention.text,
                    created_ts=intention.created_ts,
                    weight=self._weight(intention.created_ts, intention.done_ts),
                    reads=reads,
                    total_reads=state["total"],
                    on_idea_reads=state["on_idea"],
                    closed=closed,
                    closed_ts=intention.done_ts,
                )
            )
        return steers

    async def record(self, intention_id: str, page: Path, outcome: HeartbeatOutcome) -> None:
        """Appends the read of `page` and its verdict to the steer's reads."""
        async with self._lock:
            state = await self._state(intention_id)
            state["reads"].append(
                SteerRead(
                    page=page.as_posix(),
                    ts=self._clock(),
                    on_subject=outcome.on_subject,
                    cues=[] if outcome.gist is None else list(outcome.gist.cues),
                    gist=None if outcome.gist is None else outcome.gist.text,
                ).model_dump()
            )
            state["total"] += 1
            state["on_idea"] += 1 if outcome.on_subject else 0
            state["reads"] = state["reads"][-KEPT_READS:]
            await self._kv.set(KEY + intention_id, json.dumps(state))

    def _weight(self, created_ts: float, now: float) -> float:
        return min(1.0, 0.5 ** ((now - created_ts) / (self._half_life_days * 86_400.0)))

    async def _state(self, intention_id: str) -> dict:
        stored = await self._kv.get(KEY + intention_id)
        if stored is None:
            return {"reads": [], "total": 0, "on_idea": 0, "closed": None}
        return json.loads(stored)

    async def _close(self, intention: Intention, state: dict, reason: str, now: float) -> None:
        await self._kv.set(
            KEY + intention.intention_id, json.dumps({**state, "closed": reason})
        )
        await self._store.close(intention.intention_id, "done", now)
