import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import numpy as np
from claude_agent_sdk import SdkMcpTool
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import Place, SignalLine, TaskRequest, WorkerEvent
from jarvis.ids import new_id
from jarvis.memory.embedder import Embedder
from jarvis.places.place_store import PlaceStore
from jarvis.places.place_tools import PlaceTools
from jarvis.signals.signal_renderer import SignalRenderer

FIND_K = 5
BRIEF_K = 5

SURVEY_QUESTION = (
    "Survey your folder so Jarvis knows where things are. Look at its top two levels and at "
    "the obvious markers of a project: README files, pyproject.toml, package.json, .git "
    "folders, folders of papers or notes, a wiki. Return the places a person is likely to ask "
    "about, each with its absolute path and one line on what is there."
)
SURVEY_DONE = "15 to 30 places in `places`, each with an absolute path and one line."


class PlaceBook:
    """Where things are, found by words and meaning and checked on disk when found.

    Places come from worker answers and the place tools. `find(query)` ranks every place by the
    cosine of its vector with the query's, plus one when the query occurs in its path or line
    (case folded); it returns the best `FIND_K` with their age, checks each path on disk, marking
    a gone one stale and a returned one present. `brief(question)` returns the `[Context]` lines
    of the best places for a worker brief, checked on disk the same way. `follow()` stores the
    places of every finished worker answer. `survey_if_empty(submit)` starts one read-only survey
    task when the store is empty.
    """

    def __init__(
        self,
        store: PlaceStore,
        embedder: Embedder,
        bus: EventBus,
        root: Path,
        trusted: list[Path],
        ago: Callable[[float, float], str],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._bus = bus
        self._folders = [root, *trusted]
        self._ago = ago
        self._clock = clock
        self._renderer = SignalRenderer()

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the place tools."""
        return PlaceTools(self).tools

    async def remember(self, path: str, what: str) -> str:
        """Stores `path` with `what`, or returns why the path stays out."""
        refusal = await self._refusal(path)
        if refusal is not None:
            return refusal
        await self._remember(path, what)
        return f"Remembered {path}."

    async def find(self, query: str) -> list[str]:
        """Returns the best `FIND_K` places for `query` as their lines.

        Each path is checked on disk: a present one is stamped used and reads present, a missing
        one is stamped stale and its line ends `| missing on disk`.
        """
        now = self._clock()
        checked = await self._checked(await self._rank(query, FIND_K), now)
        await self._store.used([place.path for place, present in checked if present], now)
        return [
            self._line(place.model_copy(update={"uses": place.uses + 1}), now)
            if present
            else self._line(place, now)
            for place, present in checked
        ]

    async def brief(self, question: str) -> list[str]:
        """Returns the best `BRIEF_K` places for `question` as `[Context]` lines.

        Each path is checked on disk as `find` checks it; a brief counts no use.
        """
        now = self._clock()
        checked = await self._checked(await self._rank(question, BRIEF_K), now)
        await self._store.present([place.path for place, present in checked if present])
        return [
            self._renderer.render(
                [SignalLine(tag="Context", label=None, text="Place: " + self._line(place, now))]
            )
            for place, _ in checked
        ]

    async def follow(self) -> None:
        """Stores the places of every finished worker answer until cancelled."""
        subscription = self._bus.subscribe(WorkerEvent)
        try:
            async for event in subscription:
                if event.status == "done":
                    await self._follow(event)
        finally:
            subscription.close()

    async def survey_if_empty(self, submit: Callable[[TaskRequest], Awaitable[Any]]) -> None:
        """Submits one read-only survey task when no place is stored."""
        if await self._store.count() != 0:
            return
        request = TaskRequest(
            task_id=new_id("K"),
            conversation_id=None,
            origin_turn_id=None,
            question=SURVEY_QUESTION,
            kind="research",
            effort="low",
            created_ts=self._clock(),
            started_by="reflection",
            said="",
            done_when=SURVEY_DONE,
            cwd=None,
            writes=[],
        )
        await submit(request)
        logger.info("Folder survey started as {}", request.task_id)

    async def _follow(self, event: WorkerEvent) -> None:
        for note in event.places:
            try:
                refusal = await self._refusal(note.path)
                if refusal is not None:
                    logger.info("Place {} skipped: {}", note.path, refusal)
                    continue
                await self._remember(note.path, note.what)
            except Exception:
                logger.exception("Place {} failed to store", note.path)

    async def _refusal(self, path: str) -> str | None:
        target = Path(path)
        if not target.is_absolute():
            return f"{path} is a relative path; give the full path from /."
        resolved = target.resolve()
        if not any(resolved.is_relative_to(folder.resolve()) for folder in self._folders):
            return f"{path} lies outside your folder."
        if not await asyncio.to_thread(target.exists):
            return f"{path} is missing from the disk."
        return None

    async def _remember(self, path: str, what: str) -> None:
        vector = (await self._embedder.documents([f"{path} {what}"]))[0]
        await self._store.put(path, what, vector, self._clock())

    async def _rank(self, query: str, k: int) -> list[tuple[Place, float]]:
        vector = await self._embedder.query(query)
        folded = query.casefold()
        scored = []
        for place, place_vector in await self._store.all():
            score = _cosine(place_vector, vector)
            if folded in place.path.casefold() or folded in place.what.casefold():
                score += 1.0
            scored.append((place, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:k]

    async def _checked(
        self, ranked: list[tuple[Place, float]], now: float
    ) -> list[tuple[Place, bool]]:
        checked = []
        for place, _ in ranked:
            if await asyncio.to_thread(Path(place.path).exists):
                checked.append((place.model_copy(update={"stale_ts": None}), True))
                continue
            await self._store.stale(place.path, now)
            checked.append(
                (place.model_copy(update={"stale_ts": place.stale_ts or now}), False)
            )
        return checked

    def _line(self, place: Place, now: float) -> str:
        line = (
            f"{place.path} | {place.what} | used {self._ago(place.last_used_ts, now)} | "
            f"{place.uses} uses"
        )
        return line if place.stale_ts is None else f"{line} | missing on disk"


def _cosine(vector: np.ndarray | None, other: np.ndarray) -> float:
    if vector is None:
        return 0.0
    denominator = float(np.linalg.norm(vector) * np.linalg.norm(other))
    return 0.0 if denominator == 0.0 else float(np.dot(vector, other)) / denominator
