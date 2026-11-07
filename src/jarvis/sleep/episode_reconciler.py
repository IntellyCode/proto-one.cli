import time
from datetime import datetime
from zoneinfo import ZoneInfo

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Memory, MemoryKind, MemoryOp, TurnRecord, WorkerTaskRecord
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.sentence_checker import SentenceChecker
from jarvis.sleep.task_state_guard import OPEN, TASK_STATE_RULE, TaskStateGuard

STORED_KINDS: list[MemoryKind] = ["fact", "stance", "note", "preference", "lesson"]


class EpisodeReconciler:
    """The long-tier job that checks each stored episode once against its conversation's records.

    A due episode is an active episode with a `conversation_id`, an unset `attrs.reconciled_ts`,
    and either no `attrs.task_ids` (an episode stored before task state was recorded) or at least
    one task id; it waits while a task of its conversation is queued or running. Its sentences go
    through `TaskStateGuard`, then one `SentenceChecker` query judges the rest under
    `TASK_STATE_RULE` against the conversation's transcript with task markers, its presence
    lines, its task records and the active memories stored from its turns. An episode with a
    failed sentence is superseded by an `update` whose text keeps the passing sentences and adds
    one code-written sentence of the true state per task, naming the task by the first sentence
    of its question, with `attrs.corrected_reason="task_state"` and the task ids from the
    records; every other due episode gets an `annotate` of `reconciled_ts`. Both
    carry `reconciled_ts`, so each episode is checked once. The vectors of the updates are
    computed first; the ops of one run then commit in one `pass_scope` under author
    `sleep_agent` and run id `reconcile-<local date>`.

    Args:
        gateway: The Claude gateway, which answers the `verifier` budget check.
        checker: The sentence checker.
        store: The memory store.
        config: The Jarvis configuration; `time.timezone` sets the local date of the run id.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        checker: SentenceChecker,
        store: MemoryStore,
        config: JarvisConfig,
    ):
        self._gateway = gateway
        self._checker = checker
        self._store = store
        self._guard = TaskStateGuard()
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)

    async def run(self):
        """Reconciles every due episode; a run refused by the `verifier` budget writes nothing."""
        store = self._store
        episodes = [memory for memory in await store.memories.by_kind(["episode"]) if _due(memory)]
        if not episodes:
            return
        if not await self._gateway.allows("verifier"):
            logger.info("Verifier budget spent; {} episodes wait for reconciliation", len(episodes))
            return
        run_id = f"reconcile-{datetime.now(self._zone).date().isoformat()}"
        stored = await store.memories.by_kind(STORED_KINDS)
        ops = []
        for episode in episodes:
            attrs = episode.attrs
            conversation_id = attrs["conversation_id"]
            tasks = await store.tasks.for_conversation(
                conversation_id, attrs["t_start"], attrs["t_end"]
            )
            if any(task.status in OPEN for task in tasks):
                continue
            turns = await store.turns.conversation(conversation_id)
            turn_ids = {turn.turn_id for turn in turns}
            memories = [memory for memory in stored if turn_ids & set(memory.source_turn_ids)]
            rollups = await store.presence.rollups(attrs["t_start"], attrs["t_end"])
            sentences = SentenceChecker.split(episode.text)
            guarded = [sentence for sentence in sentences if not self._guard.fails(sentence, tasks)]
            verdicts = await self._checker.check(
                guarded,
                store.transcripts.evidence(turns, tasks, memories, rollups),
                TASK_STATE_RULE,
                run_id,
            )
            kept = [
                sentence
                for sentence, verdict in zip(guarded, verdicts, strict=True)
                if verdict.supported
            ]
            now = time.time()
            if len(kept) == len(sentences):
                ops.append(_annotated(episode, now))
                continue
            failed = [sentence for sentence in sentences if sentence not in kept]
            logger.info("Episode {} fails reconciliation: {}", episode.id, " | ".join(failed))
            ops.append(_corrected(episode, kept, tasks, turns, now))
        if not ops:
            return
        texts = [op.text for op in ops if op.op == "update"]
        vectors = await store.embedder.documents(texts) if texts else None
        async with store.pass_scope(None, None) as scope:
            await scope.apply(ops, "sleep_agent", run_id, vectors)
        logger.info(
            "Reconciliation {}: {} episodes corrected, {} confirmed",
            run_id,
            len(texts),
            len(ops) - len(texts),
        )


def _due(episode: Memory) -> bool:
    attrs = episode.attrs
    if "conversation_id" not in attrs or attrs.get("reconciled_ts") is not None:
        return False
    return "task_ids" not in attrs or bool(attrs["task_ids"])


def _annotated(episode: Memory, now: float) -> MemoryOp:
    return MemoryOp(
        op="annotate",
        kind="episode",
        target_id=episode.id,
        text=None,
        attrs={"reconciled_ts": now},
        importance=None,
        confidence=None,
        scope=None,
    )


def _corrected(
    episode: Memory,
    kept: list[str],
    tasks: list[WorkerTaskRecord],
    turns: list[TurnRecord],
    now: float,
) -> MemoryOp:
    delivered = {
        turn.task_id
        for turn in turns
        if turn.end_of_turn_mode == "proactive" and turn.task_id is not None
    }
    text = " ".join([*kept, *(_task_sentence(task, task.task_id in delivered) for task in tasks)])
    return MemoryOp(
        op="update",
        kind="episode",
        target_id=episode.id,
        text=text,
        attrs={
            "task_ids": [task.task_id for task in tasks],
            "open_task_ids": [],
            "reconciled_ts": now,
            "corrected_reason": "task_state",
        },
        importance=None,
        confidence=None,
        scope=None,
    )


def _task_sentence(task: WorkerTaskRecord, delivered: bool) -> str:
    question = SentenceChecker.split(task.question)[0]
    match task.status:
        case "done" if delivered:
            return f'The background task "{question}" is done, and its answer was delivered.'
        case "done":
            return f'The background task "{question}" is done.'
        case "cancelled":
            return f'The background task "{question}" was cancelled.'
        case _:
            return f'The background task "{question}" failed.'
