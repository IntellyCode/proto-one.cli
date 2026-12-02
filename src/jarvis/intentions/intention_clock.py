import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.contracts import Injection, Intention, SignalLine, SpeechProposal
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore
from jarvis.signals.signal_renderer import SignalRenderer

PROPOSAL_S = 1800.0


class IntentionClock:
    """Proposes due clock intentions to System 1 and closes each once it is delivered.

    `run` reads its clock as the run's start, then every `tick_s` reads the due intentions.
    A due intention whose id `delivered` returns closes as done. One whose proposal is still
    live waits. Every other one becomes one `intention` speech proposal, live for 30 minutes;
    one due before the run's start says its original time and that it came before Jarvis last
    started, and one proposed again after an unheard proposal says its original time. An
    intention that fails to fire is logged and the others go on.
    """

    def __init__(
        self,
        store: IntentionStore,
        propose: Callable[[SpeechProposal], Awaitable[Any]],
        time_text: Callable[[float], str],
        delivered: Callable[[float], Awaitable[set[str]]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        tick_s: float = 15.0,
    ) -> None:
        self._store = store
        self._propose = propose
        self._time_text = time_text
        self._delivered = delivered
        self._started_ts: float | None = None
        self._live: dict[str, float] = {}
        self._clock = clock
        self._sleep = sleep
        self._tick_s = tick_s

    async def run(self) -> None:
        """Fires the due intentions, waits `tick_s`, and repeats until cancelled."""
        self._started_ts = self._clock()
        while True:
            await self._fire()
            await self._sleep(self._tick_s)

    async def _fire(self) -> None:
        now = self._clock()
        due = await self._store.due(now)
        if not due:
            return
        delivered = await self._delivered(min(intention.created_ts for intention in due))
        for intention in due:
            try:
                await self._handle(intention, now, delivered)
            except Exception:
                logger.exception("Intention {} failed to fire", intention.intention_id)

    async def _handle(self, intention: Intention, now: float, delivered: set[str]) -> None:
        if intention.intention_id in delivered:
            await self._store.close(intention.intention_id, "done", now)
            self._live.pop(intention.intention_id, None)
            logger.debug(
                "Intention delivered: intention={} due_ts={} outcome=done",
                intention.intention_id,
                intention.due_ts,
            )
            return
        live_until = self._live.get(intention.intention_id, 0.0)
        if live_until > now:
            logger.debug(
                "Intention deferred: intention={} due_ts={} live_until_ts={}",
                intention.intention_id,
                intention.due_ts,
                live_until,
            )
            return
        text = f"a reminder you held is due: {intention.text}"
        due_at = self._time_text(intention.due_ts)
        if intention.due_ts < self._started_ts:
            text += f" (it was due at {due_at}, before you last started)"
        elif intention.intention_id in self._live:
            text += f" (it was due at {due_at})"
        line = SignalRenderer().render([SignalLine(tag="Task", label=None, text=text)])
        proposal = SpeechProposal(
            proposal_id=new_id("Q"),
            source="intention",
            source_ref=intention.intention_id,
            priority=2,
            injection=Injection(
                kind="intention", lines=[line], source_ref=intention.intention_id
            ),
            evidence_ids=[],
            created_ts=now,
            expires_ts=now + PROPOSAL_S,
        )
        await self._propose(proposal)
        self._live[intention.intention_id] = proposal.expires_ts
        logger.debug(
            "Intention proposed: intention={} due_ts={} live_until_ts={}",
            intention.intention_id,
            intention.due_ts,
            proposal.expires_ts,
        )
