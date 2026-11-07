import time

from loguru import logger

from jarvis.config.sleep_config import SleepConfig
from jarvis.contracts import Memory, MemoryOp
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sleep.memory_ops_batch import MemoryOpsBatch
from jarvis.sleep.op_decision import OpDecision

THROUGH_KEY = "sleep.dedup_through_ts"
NEIGHBOURS = 10


class FactDeduper:
    """The long-tier job that merges near-duplicate facts through the sleep agent's decisions.

    Each active fact created after `kv[THROUGH_KEY]` is a candidate against its active fact
    neighbours at cosine `dedup_min_cosine` or more; a fact named in an earlier pair of the run
    joins no further pair. One Sonnet query at effort medium (role `sleep_agent`, no tools,
    `max_turns=1`, a cap of `dedup_budget_usd`, `sleep_ops.md`) decides one op per candidate:
    `none` archives the candidate, which repeats its neighbour; `update` replaces the neighbour
    with the merged text and archives the candidate; `archive` retires the neighbour; `add` keeps
    both. A decision targeting a fact
    outside the candidate's neighbours, or one already changed in the run, is logged and dropped.
    The vectors are computed after the query; the ops and the new `kv[THROUGH_KEY]`, the latest
    candidate's creation time, commit in one `pass_scope` under author `sleep_agent`. A run
    refused by the `sleep_agent` budget writes nothing.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        prompts: PromptLibrary,
        config: SleepConfig,
    ):
        self._gateway = gateway
        self._store = store
        self._prompts = prompts
        self._min_cosine = config.dedup_min_cosine
        self._max_budget_usd = config.dedup_budget_usd

    async def run(self):
        """Decides and applies the merges of the facts created since the watermark."""
        store = self._store
        through = float(await store.kv.get(THROUGH_KEY) or 0.0)
        facts = [
            fact for fact in await store.memories.by_kind(["fact"]) if fact.created_ts > through
        ]
        if not facts:
            return
        if not await self._gateway.allows("sleep_agent"):
            logger.info("Sleep budget spent; {} facts wait for dedup", len(facts))
            return
        contested: list[tuple[Memory, list[Memory]]] = []
        paired: set[str] = set()
        for fact in facts:
            if fact.id in paired:
                continue
            near = await store.memories.neighbours(
                fact.text, "fact", NEIGHBOURS, self._min_cosine
            )
            others = [memory for memory, _ in near if memory.id not in paired | {fact.id}]
            if others:
                contested.append((fact, others))
                paired |= {fact.id, *(memory.id for memory in others)}
        ops = await self._decided(contested) if contested else []
        texts = [op.text for op in ops if op.op == "update"]
        vectors = await store.embedder.documents(texts) if texts else None
        watermark = str(max(fact.created_ts for fact in facts))
        async with store.pass_scope(None, None, kv={THROUGH_KEY: watermark}) as scope:
            if ops:
                await scope.apply(ops, "sleep_agent", f"dedup-{int(time.time())}", vectors)
        logger.info("Fact dedup: {} pairs, {} ops", len(contested), len(ops))

    async def _decided(self, contested: list[tuple[Memory, list[Memory]]]) -> list[MemoryOp]:
        system_prompt = self._prompts.file("sleep_ops")
        cwd = system_prompt.parents[1] / "sleep"
        cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "sleep_agent",
            "medium",
            "fact-dedup",
            system_prompt=system_prompt,
            cwd=cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
            stateless=True,
        )
        try:
            text, _ = await session.text(_prompt(contested))
        finally:
            await session.close()
        ops = []
        done: set[str] = set()
        for decision in JsonReply.parse(text, MemoryOpsBatch).decisions:
            new = _ops(decision, contested)
            if any(op.target_id in done for op in new):
                logger.warning("Dedup decision {} dropped; its fact already changed", decision)
                continue
            done |= {op.target_id for op in new}
            ops += new
        return ops


def _ops(decision: OpDecision, contested: list[tuple[Memory, list[Memory]]]) -> list[MemoryOp]:
    if decision.op == "add" or not 0 <= decision.candidate_index < len(contested):
        return []
    candidate, neighbours = contested[decision.candidate_index]
    if decision.op == "none":
        return [_archive(candidate.id)]
    targets = {memory.id: memory for memory in neighbours}
    if decision.target_id not in targets:
        logger.warning("Dedup decision targets {}, outside the neighbours", decision.target_id)
        return []
    if decision.op == "archive":
        return [_archive(decision.target_id)]
    target = targets[decision.target_id]
    notes = target.attrs.get("source_note_ids", []) + candidate.attrs.get("source_note_ids", [])
    return [
        MemoryOp(
            op="update",
            kind="fact",
            target_id=target.id,
            text=decision.text or target.text,
            attrs={"source_note_ids": list(dict.fromkeys(notes))},
            importance=max(target.importance, candidate.importance),
            confidence=None,
            source_turn_ids=candidate.source_turn_ids,
            scope=None,
        ),
        _archive(candidate.id),
    ]


def _archive(memory_id: str) -> MemoryOp:
    return MemoryOp(
        op="archive",
        kind="fact",
        target_id=memory_id,
        text=None,
        importance=None,
        confidence=None,
        scope=None,
    )


def _prompt(contested: list[tuple[Memory, list[Memory]]]) -> str:
    blocks = []
    for index, (candidate, neighbours) in enumerate(contested):
        lines = [f"[{index}] fact about {candidate.attrs.get('subject')}: {candidate.text}"]
        lines += [
            f"    existing [{memory.id}] confidence {memory.confidence:.2f}: {memory.text}"
            for memory in neighbours
        ]
        blocks.append("\n".join(lines))
    return (
        "Each candidate below is a fact already stored, set beside stored facts that sit very "
        "close to it.\n\nCandidates:\n" + "\n".join(blocks)
    )
