import time
from collections.abc import Callable
from datetime import date, datetime
from datetime import time as clock

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Memory, MemoryKind, MemoryOp
from jarvis.memory import MemoryStore, scoring
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.one_shot import OneShot
from jarvis.sleep.day_summary_draft import DaySummaryDraft
from jarvis.sleep.gist_long_pass import GistLongPass

DAY_KEY = "sleep.last_daily_date"
BUILT_KEY = "sleep.day_built_ts"
DAY_KINDS: list[MemoryKind] = ["episode", "fact", "stance", "reflection", "gist", "note"]
REFLECTION_IMPORTANCE = 0.7


class DailyPass:
    """The daily-tier job: the day's summary and reflection, decay, the gist audit and reviews.

    For the day `covered_day` returns, when it is later than `kv[DAY_KEY]`, or equal to it with
    a session episode of the day written after `kv[BUILT_KEY]`, the start of the run that built
    the day's summary, one Sonnet query at
    effort medium (role `sleep_agent`, no tools, a cap of `sleep.daily_budget_usd`,
    `sleep_daily.md`) reads the session episodes of that day and the memories written that day,
    leaving out
    flagged memories and a stance that cites one. Notes written from withheld turns leave the
    day. Its summary
    becomes an `episode` with `attrs.day` and `attrs.episode_ids` citing the session episodes;
    when the day's summed
    importance, on the 1 to 10 scale, exceeds `reflection_threshold`, its reflection becomes a
    `reflection` citing the day's memories. A rebuilt day's summary cites every session episode
    of the day, archives the summary it replaces and writes no reflection. A day with neither
    session episodes nor a due reflection makes no query. Then code archives every episode and
    fact without a pin and outside the core whose retrievability has fallen below
    `memory.archive_below_retrievability`; `GistLongPass.reverify` audits the
    `audit_gists` gists with the oldest `verified_ts`; and each gist re-read since its review fell
    due has its `next_review_ts` cleared. Every op and the new `kv[DAY_KEY]` commit in one
    `pass_scope` under author `sleep_agent`. A run refused by the `sleep_agent` or `verifier`
    budget writes nothing.

    Args:
        gateway: The Claude gateway.
        store: The memory store.
        prompts: The prompt library.
        gists: The long gist pass, whose `reverify` runs the audit.
        config: The Jarvis configuration; `time.timezone` sets the local day.
        covered_day: Returns the day the pass covers.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        prompts: PromptLibrary,
        gists: GistLongPass,
        config: JarvisConfig,
        covered_day: Callable[[], date],
    ) -> None:
        self._gateway = gateway
        self._covered_day = covered_day
        self._store = store
        self._gists = gists
        self._config = config
        self._zone = config.time.zone
        self._summary = OneShot(
            gateway,
            "sleep_agent",
            lambda: prompts.file("sleep_daily"),
            config.paths.data_dir / "run" / "sleep",
            config.sleep.daily_budget_usd,
            "medium",
        )

    async def run(self) -> None:
        """Runs the daily pass for the covered day."""
        if not await self._gateway.allows("sleep_agent", "verifier"):
            logger.info("Daily pass held by the budget")
            return
        store = self._store
        now = time.time()
        day = self._covered_day()
        last = await store.kv.get(DAY_KEY)
        built = await store.kv.get(BUILT_KEY)
        ops = []
        if last is None or date.fromisoformat(last) < day:
            ops += await self._summaries(day, None)
        elif date.fromisoformat(last) == day and built is not None:
            ops += await self._summaries(day, float(built))
        decayed = self._decayed(await store.memories.by_kind(["episode", "fact"]), now)
        ops += decayed
        gists = await store.memories.by_kind(["gist"])
        oldest = sorted(gists, key=lambda gist: gist.attrs["verified_ts"])
        ops += await self._gists.reverify(oldest[: self._config.sleep.audit_gists])
        ops += [
            _cleared(gist)
            for gist in gists
            if gist.attrs.get("next_review_ts") is not None
            and gist.attrs.get("last_encounter_ts", 0.0) >= gist.attrs["next_review_ts"]
        ]
        texts = [op.text for op in ops if op.op in ("add", "update")]
        vectors = await store.embedder.documents(texts) if texts else None
        stamps = {DAY_KEY: day.isoformat(), BUILT_KEY: str(now)}
        async with store.pass_scope(None, None, kv=stamps) as scope:
            if ops:
                await scope.apply(ops, "sleep_agent", f"daily-{day.isoformat()}", vectors)
        logger.info("Daily pass for {}: {} ops", day.isoformat(), len(ops))
        logger.info(
            "Daily pass archives {} episodes and {} facts",
            sum(op.kind == "episode" for op in decayed),
            sum(op.kind == "fact" for op in decayed),
        )

    async def stale(self, day: date) -> bool:
        """Returns whether the summary of `day` awaits a build or a rebuild."""
        last = await self._store.kv.get(DAY_KEY)
        built = await self._store.kv.get(BUILT_KEY)
        if last is None or date.fromisoformat(last) < day or built is None:
            return True
        episodes = await self._store.memories.by_kind(["episode"])
        return any(
            "conversation_id" in memory.attrs and memory.created_ts > float(built)
            for memory in episodes
        )

    async def _summaries(self, day: date, built: float | None) -> list[MemoryOp]:
        start = datetime.combine(day, clock.min, self._zone).timestamp()
        end = start + 86_400.0
        flagged = await self._store.memories.flagged_ids()
        memories = [
            memory
            for memory in await self._store.memories.by_kind(DAY_KINDS)
            if start <= memory.created_ts < end and not scoring.excluded(memory, flagged)
        ]
        previous = [
            memory
            for memory in memories
            if memory.kind == "episode" and memory.attrs.get("day") == day.isoformat()
        ]
        memories = [memory for memory in memories if memory not in previous]
        withheld = await self._store.turns.withheld(
            [memory.attrs["turn_id"] for memory in memories if memory.kind == "note"]
        )
        memories = [
            memory
            for memory in memories
            if memory.kind != "note" or memory.attrs["turn_id"] not in withheld
        ]
        episodes = [
            memory
            for memory in memories
            if memory.kind == "episode" and "conversation_id" in memory.attrs
        ]
        if built is not None and not any(episode.created_ts > built for episode in episodes):
            return []
        importance = sum(memory.importance * 10 for memory in memories)
        due = built is None and importance > self._config.sleep.reflection_threshold
        if not episodes and not due:
            return []
        draft, _ = await self._summary.ask(
            _prompt(day, episodes, memories, importance, due, self._config),
            DaySummaryDraft,
            "daily",
        )
        ops = []
        if episodes and draft.text:
            ops += [_archived(memory) for memory in previous]
            ops.append(
                MemoryOp(
                    op="add",
                    kind="episode",
                    target_id=None,
                    text=draft.text,
                    attrs={
                        "day": day.isoformat(),
                        "episode_ids": [episode.id for episode in episodes],
                        "evidence_refs": [episode.id for episode in episodes],
                        "topics": draft.topics,
                    },
                    importance=draft.importance / 10,
                    confidence=None,
                    scope=None,
                )
            )
        if due and draft.reflection:
            ops.append(
                MemoryOp(
                    op="add",
                    kind="reflection",
                    target_id=None,
                    text=draft.reflection,
                    attrs={
                        "trigger": "daily",
                        "evidence_refs": [memory.id for memory in memories],
                        "escalation_id": None,
                    },
                    importance=REFLECTION_IMPORTANCE,
                    confidence=None,
                    scope=None,
                )
            )
        return ops

    def _decayed(self, memories: list[Memory], now: float) -> list[MemoryOp]:
        below = self._config.memory.archive_below_retrievability
        return [
            _archived(memory)
            for memory in memories
            if memory.attrs.get("pinned") is not True
            and memory.core_rank is None
            and scoring.retrievability(
                (now - memory.last_accessed_ts) / 86400, memory.strength
            )
            < below
        ]


def _archived(memory: Memory) -> MemoryOp:
    return MemoryOp(
        op="archive",
        kind=memory.kind,
        target_id=memory.id,
        text=None,
        importance=None,
        confidence=None,
        scope=None,
    )


def _cleared(gist: Memory) -> MemoryOp:
    return MemoryOp(
        op="annotate",
        kind="gist",
        target_id=gist.id,
        text=None,
        attrs={"next_review_ts": None},
        importance=None,
        confidence=None,
        scope=None,
    )


def _prompt(
    day: date,
    episodes: list[Memory],
    memories: list[Memory],
    importance: float,
    due: bool,
    config: JarvisConfig,
) -> str:
    sessions = "\n".join(f"[{episode.id}] {episode.text}" for episode in episodes) or "none"
    written = "\n".join(
        f"[{memory.id}] {memory.kind} | importance {memory.importance * 10:.0f} | {memory.text}"
        for memory in memories
    )
    verdict = "due" if due else "not due"
    return (
        f"Day: {day.isoformat()}\n\n"
        f"Session episodes of the day, one per conversation:\n{sessions}\n\n"
        f"Memories written that day:\n{written}\n\n"
        f"Reflection: {verdict} (summed importance {importance:.0f}, threshold "
        f"{config.sleep.reflection_threshold})"
    )
