import time
from collections.abc import Callable
from typing import Any

import numpy as np
from claude_agent_sdk import SdkMcpTool
from loguru import logger

from jarvis.contracts import FindingSource, SignalLine, WaitingFinding
from jarvis.findings.finding_store import FindingStore
from jarvis.findings.finding_tools import FindingTools
from jarvis.ids import new_id
from jarvis.memory.embedder import Embedder
from jarvis.memory.turn_log import TurnLog

RIDE_GUARD = 10


class FindingShelf:
    """Findings that wait for their moment.

    `keep(source, source_ref, text, turn_id)` stores a finding with its embedding and an expiry
    `expire_s` after now. A finding from a withheld turn stays off the shelf.
    `lines(text, conversation_id)` returns, as `[Background thought]`
    lines, the open findings whose cosine with the turn's words reaches `min_cosine`, best
    first, and marks them surfaced. `lines` returns at most `RIDE_GUARD` (10) findings per turn,
    a runaway guard; one or none is the usual count. `waiting(conversation_id)` returns every
    open finding and marks them surfaced.
    """

    def __init__(
        self,
        store: FindingStore,
        embedder: Embedder,
        turns: TurnLog,
        min_cosine: float,
        expire_s: float,
        ago: Callable[[float, float], str],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._turns = turns
        self._min_cosine = min_cosine
        self._expire_s = expire_s
        self._ago = ago
        self._clock = clock

    async def keep(
        self,
        source: FindingSource,
        source_ref: str,
        text: str,
        turn_id: str | None = None,
    ) -> None:
        """Stores `text` as a finding that waits for its moment."""
        if turn_id is not None and turn_id in await self._turns.withheld([turn_id]):
            logger.info(
                "Finding from {} stays off the shelf: its turn is off the record", source_ref
            )
            return
        now = self._clock()
        vector = (await self._embedder.documents([text]))[0]
        finding = WaitingFinding(
            finding_id=new_id("W"),
            source=source,
            source_ref=source_ref,
            text=text,
            created_ts=now,
            expires_ts=now + self._expire_s,
        )
        await self._store.add(finding, vector)
        logger.info("Finding {} waits ({})", finding.finding_id, source)

    async def lines(self, text: str, conversation_id: str) -> list[SignalLine]:
        """Returns the open findings close to `text` as `[Background thought]` lines."""
        now = self._clock()
        opened = await self._store.open(now)
        if not opened:
            return []
        query = await self._embedder.query(text)
        cosines = np.stack([vector for _, vector in opened]) @ query
        scored = [
            (float(cosine), finding)
            for (finding, _), cosine in zip(opened, cosines, strict=True)
            if cosine >= self._min_cosine
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        chosen = [finding for _, finding in scored[:RIDE_GUARD]]
        await self._store.surface([finding.finding_id for finding in chosen], now, conversation_id)
        return [
            SignalLine(tag="BackgroundThought", label=None, text=finding.text)
            for finding in chosen
        ]

    async def waiting(self, conversation_id: str | None) -> list[WaitingFinding]:
        """Returns every open finding and marks them surfaced."""
        now = self._clock()
        findings = [finding for finding, _ in await self._store.open(now)]
        await self._store.surface(
            [finding.finding_id for finding in findings], now, conversation_id
        )
        return findings

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the finding tools."""
        return FindingTools(self, self._ago).tools
