import time
from datetime import date, datetime, timedelta
from datetime import time as clock
from zoneinfo import ZoneInfo

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Memory, MemoryKind, MemoryOp
from jarvis.memory import MemoryStore, scoring
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sleep.day_summary_draft import DaySummaryDraft
from jarvis.sleep.gist_long_pass import GistLongPass

DAY_KEY = "sleep.last_daily_date"
DAY_KINDS: list[MemoryKind] = ["episode", "fact", "stance", "reflection", "gist", "note"]
REFLECTION_IMPORTANCE = 0.7
DECAY_AGE_S = 30 * 86_400.0
DECAY_FLOOR = 0.02


class DailyPass:
    """The daily-tier job: the day's summary and reflection, decay, the gist audit and reviews.

    For each previous local day after `kv[DAY_KEY]`, one Sonnet query at effort medium (role
    `sleep_agent`, no tools, `max_turns=1`, a cap of `sleep.daily_budget_usd`, `sleep_daily.md`)
    reads the session episodes of yesterday and the memories written that day, leaving out
    flagged memories and a stance that cites one. Its summary
    becomes an `episode` with `attrs.day` and `attrs.episode_ids` citing the session episodes;
    when the day's summed
    importance, on the 1 to 10 scale, exceeds `reflection_threshold`, its reflection becomes a
    `reflection` citing the day's memories. A day with neither session episodes nor a due
    reflection makes no query. Then code archives every episode older than 30 days with
    `access_count` 0 and `retention x importance` under 0.02; `GistLongPass.reverify` audits the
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
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        prompts: PromptLibrary,
        gists: GistLongPass,
        config: JarvisConfig,
    ):
        self._gateway = gateway
        self._store = store
        self._prompts = prompts
        self._gists = gists
        self._config = config
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)

    async def run(self):
        """Runs the daily pass for yesterday."""
        if not await self._gateway.allows("sleep_agent", "verifier"):
            logger.info("Daily pass held by the budget")
            return
        store = self._store
        now = time.time()
        day = datetime.now(self._zone).date() - timedelta(days=1)
        last = await store.kv.get(DAY_KEY)
        ops = []
        if last is None or date.fromisoformat(last) < day:
            ops += await self._summaries(day)
        ops += self._decayed(await store.memories.by_kind(["episode"]), now)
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
        async with store.pass_scope(None, None, kv={DAY_KEY: day.isoformat()}) as scope:
            if ops:
                await scope.apply(ops, "sleep_agent", f"daily-{day.isoformat()}", vectors)
        logger.info("Daily pass for {}: {} ops", day.isoformat(), len(ops))

    async def _summaries(self, day: date) -> list[MemoryOp]:
        start = datetime.combine(day, clock.min, self._zone).timestamp()
        end = start + 86_400.0
        flagged = await self._store.memories.flagged_ids()
        memories = [
            memory
            for memory in await self._store.memories.by_kind(DAY_KINDS)
            if start <= memory.created_ts < end and not _excluded(memory, flagged)
        ]
        episodes = [
            memory
            for memory in memories
            if memory.kind == "episode" and "conversation_id" in memory.attrs
        ]
        importance = sum(memory.importance * 10 for memory in memories)
        due = importance > self._config.sleep.reflection_threshold
        if not episodes and not due:
            return []
        draft = await self._ask(_prompt(day, episodes, memories, importance, due, self._config))
        ops = []
        if episodes and draft.text:
            ops.append(
                MemoryOp(
                    op="add",
                    kind="episode",
                    target_id=None,
                    text=draft.text,
                    attrs={
                        "day": day.isoformat(),
                        "episode_ids": [episode.id for episode in episodes],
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

    async def _ask(self, message: str) -> DaySummaryDraft:
        system_prompt = self._prompts.file("sleep_daily")
        text, _ = await self._gateway.ask_once(
            "sleep_agent",
            message,
            system_prompt,
            system_prompt.parents[1] / "sleep",
            self._config.sleep.daily_budget_usd,
            effort="medium",
            job_id="daily",
        )
        return JsonReply.parse(text, DaySummaryDraft)

    def _decayed(self, episodes: list[Memory], now: float) -> list[MemoryOp]:
        base_h = self._config.memory.retention_base_h
        return [
            MemoryOp(
                op="archive",
                kind="episode",
                target_id=episode.id,
                text=None,
                importance=None,
                confidence=None,
                scope=None,
            )
            for episode in episodes
            if now - episode.created_ts >= DECAY_AGE_S
            and episode.access_count == 0
            and scoring.retention((now - episode.last_accessed_ts) / 3600, episode.strength, base_h)
            * episode.importance
            < DECAY_FLOOR
        ]


def _excluded(memory: Memory, flagged: set[str]) -> bool:
    return bool(memory.attrs.get("flagged")) or (
        memory.kind == "stance"
        and bool(set(memory.attrs.get("evidence_refs", [])) & flagged)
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
