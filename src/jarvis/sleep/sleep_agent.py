import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import HeartbeatRecord, MaintenanceFinished, MemoryKind, MemoryOp
from jarvis.lexicon.alias_ledger import SHARED
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER
from jarvis.memory.transcript_renderer import TranscriptRenderer
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.repaired_reply import RepairedReply
from jarvis.sleep.contest_selector import ContestSelector
from jarvis.sleep.contested_draft import Draft
from jarvis.sleep.decision_applier import DecisionApplier
from jarvis.sleep.escalation_draft import EscalationDraft
from jarvis.sleep.faithfulness_check import FaithfulnessCheck
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.ingest_prompts import IngestPrompts
from jarvis.sleep.ingest_report import IngestReport
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.marker_resolver import MarkerResolver
from jarvis.sleep.memory_op_builder import MemoryOpBuilder
from jarvis.sleep.memory_ops_batch import MemoryOpsBatch
from jarvis.sleep.person_labels import PersonLabels
from jarvis.sleep.sentence_checker import SentenceChecker
from jarvis.sleep.turn_speaker_fix import TurnSpeakerFix
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

RELATED = 8
MEMORY_VERBS = {
    "add": "added", "update": "updated", "archive": "archived", "annotate": "annotated",
    "touch": "touched",
}
RELATED_KINDS: list[MemoryKind] = ["gist", "fact", "episode", "stance"]


class SleepAgent:
    """Sole writer of every memory kind outside preference, lesson and note; ingests conversations.

    One pass is one Sonnet session at effort medium with two queries; a reply to either that
    fails validation gets one repair query through `RepairedReply`. The first extracts an
    episode, facts, stances, marker resolutions and escalations from the transcript with its task
    markers, the task records block of the conversation's worker tasks, the conversation's
    remember markers (its `note` memories), the names the lexicon learned during the
    conversation, the presence rollups of the conversation and the uningested heartbeat findings.
    Each marker comes with up to 8 related active gists, facts, episodes and stances,
    `Retriever.related` over its hint and the turns from 6 before its turn to 1 after it.
    `MarkerResolver` gives every marker one valid resolution. The faithfulness step follows: one
    `SentenceChecker` query judges every episode sentence, every fact and the text of every `add`
    and `update` resolution against the transcript, the presence lines, the task records, the
    markers, the corrected names and the related memories under `MARKER_RULE`; unsupported
    sentences leave the episode, unsupported facts leave the pass and an unsupported resolution
    becomes `unresolved`. An episode with no sentence left is logged and left out. The episode's
    `attrs.task_ids` lists the conversation's tasks and `attrs.open_task_ids` the queued and
    running ones, both from the records.

    Every fact, stance and marker resolution of the reply carries a speaker label, a subject label
    and a visibility. `PersonLabels` validates the labels against the speakers of the transcript
    and the ops store them as `speaker_id`, `subject_id` and `visibility`.

    Facts and stances with no active neighbour at cosine 0.8 or above and no earlier draft of the
    same kind at that cosine become `add` ops; the second query decides `add`, `update`, `archive`
    or `none` for the rest against their stored neighbours and the earlier drafts of the batch. An
    earlier draft carries the id `D-` and its index in the batch. Of several decisions naming one
    candidate, and then of several naming one target, the first in the reply is kept and each
    other is logged and dropped. A stance update moves
    confidence by at most 0.2, and only when it adds an evidence ref. Each escalation goes to Opus
    at effort high through the escalation callable, is logged, and its answer becomes a
    `reflection`; an escalation that raises, at the daily cap or on error, is logged and fails the
    pass, which leaves the conversation uningested for the next pass. A conversation whose pass
    met the daily escalation cap waits in process for the next budget day, the local date in
    `config.time.timezone`: passes over it on the same budget day return an uningested report
    before any Claude call.

    Each resolution's op comes first in the batch, and a decision of the second query that
    targets a memory a resolution targets is logged and dropped. Once every Claude call has
    returned, the pass computes the vectors of its ops; then every op, one `sleep_log` memory
    whose `attrs.markers` records each marker's outcome, memory id and reason, the ingested
    heartbeat findings and the conversation's `ingested_ts` commit together in one `pass_scope`
    transaction. Each speaker correction the reply names moves its user turn to the corrected
    person in the same transaction, and the `sleep_log` row records each moved turn with its
    earlier and its new person in `attrs.speaker_corrections`. The markers themselves stay as the
    responder wrote them.

    Turns spoken off the record are left out. Notes written from turns outside the kept turns
    are left out.

    Args:
        gateway: The Claude gateway.
        store: The memory store.
        bus: The event bus, which carries `MaintenanceFinished`.
        owner: The owner's name, read at each pass.
        config: The Jarvis configuration.
        escalate: `WorkerPool.escalate`, which raises `RuntimeError` at the daily cap and returns
            the stored answer of a completed escalation.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        bus: EventBus,
        owner: OwnerName,
        config: JarvisConfig,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]],
    ) -> None:
        self._gateway = gateway
        self._store = store
        self._bus = bus
        self._escalate = escalate
        self._prompts = PromptLibrary(
            config.paths.config_dir / "prompts",
            config.paths.data_dir / "run",
            owner,
            config.listen.name,
        )
        self._checker = SentenceChecker(gateway, self._prompts, config.sleep.check_budget_usd)
        self._max_budget_usd = config.sleep.ingest_budget_usd
        self._owner = owner
        self._transcripts = TranscriptRenderer(owner)
        self._resolver = MarkerResolver(owner)
        self._render = IngestPrompts()
        self._builder = MemoryOpBuilder()
        self._contest = ContestSelector(store)
        self._decisions = DecisionApplier()
        self._faithfulness = FaithfulnessCheck(self._checker, self._resolver)
        self._cwd = (config.paths.data_dir / "run" / "sleep").resolve()
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
        self._deferred: dict[str, date] = {}

    async def ingest(self, conversation_id: str) -> IngestReport:
        """Runs one sleep pass over a conversation.

        A pass refused by the daily `sleep_agent` or `verifier` budget writes nothing and leaves
        the conversation uningested; a conversation outside `pending_ingest()` is logged and
        skipped before any Claude call.

        Args:
            conversation_id: The ended conversation.

        Returns:
            The report of the pass.
        """
        started = time.time()
        pending = await self._store.conversations.pending_ingest()
        if conversation_id not in {record.conversation_id for record in pending}:
            logger.info("{} awaits no ingest; the pass is skipped", conversation_id)
            return self._uningested(conversation_id)
        if self._deferred.get(conversation_id) == self._budget_day():
            logger.info("Escalation budget spent; {} waits for the next day", conversation_id)
            return self._uningested(conversation_id)
        if not await self._gateway.allows("sleep_agent", "verifier"):
            logger.info("Sleep or verifier budget spent; {} stays uningested", conversation_id)
            return self._uningested(conversation_id)
        store = self._store
        turns = await store.turns.on_record(conversation_id)
        if not turns:
            logger.info("Conversation {} was off the record; nothing ingested", conversation_id)
            await store.conversations.mark_ingested(conversation_id)
            return IngestReport(
                conversation_id=conversation_id, ingested=True, counts={},
                cost_usd=0.0, duration_s=time.time() - started,
            )
        turn_sources = self._builder.turn_sources(turns)
        tasks = await store.tasks.for_conversation(
            conversation_id, turns[0].t_start, turns[-1].t_end)
        kept = {turn.turn_id for turn in turns}
        markers = [
            memory
            for memory in await store.memories.by_kind(["note"])
            if memory.attrs["conversation_id"] == conversation_id
            and memory.attrs["turn_id"] in kept
        ]
        related = {
            marker.id: await store.retriever.related(
                self._render.window(marker, turns), RELATED_KINDS, RELATED
            )
            for marker in markers
        }
        offered = {memory.id: memory for near in related.values() for memory in near}
        names = await self._corrected_names(conversation_id)
        persons = await store.persons.persons()
        labels = PersonLabels(self._owner.label, turns, persons)
        transcript = self._transcripts.render(turns, tasks, persons=persons)
        rollups = await store.presence.rollups(turns[0].t_start, turns[-1].t_end)
        evidence = (
            f"{self._transcripts.evidence(turns, tasks, markers, rollups, persons)}\n\n"
            f"Names corrected during the conversation, heard form first:\n{names}\n\n"
            f"Related memories:\n{self._render.memories(list(offered.values()))}"
        )
        findings = await store.heartbeats.uningested()
        self._cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "sleep_agent", "medium", conversation_id, cwd=self._cwd,
            system_prompt=self._prompts.file("sleep_ingest"),
            max_budget_usd=self._max_budget_usd)
        try:
            text, result = await session.text(self._render.ingest(
                transcript, self._transcripts.records(tasks, turns),
                self._render.markers(markers, related), names,
                self._transcripts.presence(rollups), findings))
            parsed, repair_cost = await RepairedReply.parse(session, text, IngestExtraction)
            costs = [result.cost_usd, repair_cost]
            fixes = labels.corrected(parsed.speaker_corrections, turns, persons)
            extraction = labels.validated(parsed)
            resolutions = self._resolver.validated(extraction.markers, markers, related)
            episode_text, facts, resolutions = await self._faithfulness.check(
                extraction, resolutions, evidence, conversation_id
            )
            by_id = {marker.id: marker for marker in markers}
            resolved = [
                (resolution, self._resolver.op(resolution, by_id, offered, turn_sources))
                for resolution in resolutions
            ]
            drafts: list[Draft] = [*facts, *extraction.stances]
            contested, unconditional = await self._contest.select(drafts)
            ops = [op for _, op in resolved if op is not None]
            if episode_text:
                ops.append(self._builder.episode(
                    extraction.episode, episode_text, turns, tasks,
                    self._builder.episode_source(turns, turn_sources, findings)))
            else:
                logger.warning("Sleep pass over {} keeps no episode sentence", conversation_id)
            if contested:
                text, result = await session.text(
                    f"{self._prompts.text('sleep_ops')}\n\n{self._render.ops(contested, drafts)}"
                )
                reply, repair_cost = await RepairedReply.parse(session, text, MemoryOpsBatch)
                costs += [result.cost_usd, repair_cost]
                decided, adds = self._decisions.apply(
                    reply.decisions, contested, drafts, unconditional, turn_sources
                )
                ops = self._decisions.one_per_target([*ops, *decided])
                ops += adds
            else:
                ops += [self._builder.added(drafts[i], turn_sources) for i in unconditional]
        finally:
            await session.close()
        ops += await self._escalate_all(extraction.escalate, conversation_id, transcript, costs)
        counts = dict(Counter(f"{op.kind}.{op.op}" for op in ops))
        if fixes:
            counts["turn.speaker"] = len(fixes)
        cost = sum(cost for cost in costs if cost is not None)
        duration = time.time() - started
        parts = [
            f"{verb} {n} memor{'y' if n == 1 else 'ies'}"
            for op, verb in MEMORY_VERBS.items()
            if (n := sum(total for key, total in counts.items() if key.endswith(f".{op}")))
        ]
        if fixes:
            parts.append(f"corrected {len(fixes)} speaker label{'s' if len(fixes) > 1 else ''}")
        summary = (
            "Remembered the conversation: " + ", ".join(parts) + "."
            if parts else "Found nothing new to remember.")
        return await self._commit(
            conversation_id, turns[0].t_start, ops, resolved, fixes, findings, counts, cost,
            duration, summary)

    async def _escalate_all(
        self,
        drafts: list[EscalationDraft],
        conversation_id: str,
        transcript: str,
        costs: list[float | None],
    ) -> list[MemoryOp]:
        """Sends each flagged item to Opus and returns the reflection op of each answer.

        Each escalation appends its cost to `costs`; a refusal at the daily cap records the
        conversation's budget day and raises.
        """
        ops = []
        for draft in drafts:
            request = EscalationRequest(
                origin_role="sleep_agent", origin_job_id=conversation_id,
                question=draft.question, evidence=f"{draft.reason}\n\n{transcript}",
                effort="high")
            logger.info(
                "Sleep pass over {} escalates {} to Opus",
                conversation_id, request.escalation_id)
            logger.debug(
                "Sleep pass over {} escalates {} to Opus: {} ({})", conversation_id,
                request.escalation_id, draft.question, draft.reason)
            try:
                escalation = await self._escalate(request)
            except RuntimeError as error:
                self._deferred[conversation_id] = self._budget_day()
                logger.warning(
                    "Escalation {} refused; {} waits for the next day: {}",
                    request.escalation_id, conversation_id, error)
                raise
            except Exception as error:
                logger.warning(
                    "Escalation {} failed; {} stays uningested: {}",
                    request.escalation_id, conversation_id, error)
                raise
            costs.append(escalation.cost_usd)
            ops.append(self._builder.reflection(draft, escalation, conversation_id))
        return ops

    async def _commit(
        self, conversation_id: str, start_ts: float, ops: list[MemoryOp],
        resolved: list[tuple[MarkerResolution, MemoryOp | None]], fixes: list[TurnSpeakerFix],
        findings: list[HeartbeatRecord], counts: dict[str, int],
        cost: float, duration: float, summary: str,
    ) -> IngestReport:
        """Writes the pass in one scope, publishes `MaintenanceFinished` and returns the report."""
        log_text = f"Sleep pass over {conversation_id}: {summary}"
        vectors = await self._store.embedder.documents(
            [*(op.text for op in ops if op.op in ("add", "update")), log_text])
        async with self._store.pass_scope(conversation_id, marker="ingested") as scope:
            if fixes:
                await scope.correct_speakers(
                    {fix.turn_id: fix.to_person_id for fix in fixes})
            applied = await scope.apply(ops, "sleep_agent", conversation_id, vectors[:-1])
            memory_ids = iter(applied)
            records = []
            for resolution, op in resolved:
                memory_id = None if op is None else next(memory_ids)
                for note_id in resolution.note_ids:
                    records.append({
                        "note_id": note_id, "outcome": resolution.outcome,
                        "memory_id": memory_id, "reason": resolution.reason,
                    })
            attrs = {
                "conversation_id": conversation_id, "t_start": start_ts,
                "counts": counts, "cost_usd": cost,
                "duration_s": duration, "markers": records,
                **({"speaker_corrections": [fix.model_dump() for fix in fixes]} if fixes else {}),
            }
            log = MemoryOp(
                op="add", kind="sleep_log", target_id=None, text=log_text,
                attrs=attrs, importance=0.0, confidence=None, scope=None)
            await scope.apply([log], "sleep_agent", conversation_id, vectors[-1:])
            await scope.mark_heartbeats_ingested([finding.tick_id for finding in findings])
        self._bus.publish(MaintenanceFinished(
            ts=time.time(), role="sleep_agent", job_id=conversation_id,
            summary=summary, cost_usd=cost))
        logger.info("Sleep pass over {}: {} (USD {:.4f})", conversation_id, summary, cost)
        return IngestReport(
            conversation_id=conversation_id, ingested=True, counts=counts,
            cost_usd=cost, duration_s=duration,
        )

    async def _corrected_names(self, conversation_id: str) -> str:
        lexicon = self._store.lexicon
        terms = {
            term.term_id: term.term
            for term in await lexicon.terms(SHARED, ["known", "active", "retired"])
        }
        speakers = dict.fromkeys(
            [OWNER, *(person.person_id for person in await self._store.persons.persons())]
        )
        lines = [
            f'"{alias.alias}" is {terms[alias.term_id]}'
            for speaker in speakers
            for alias in await lexicon.aliases(speaker, ["candidate", "active"])
            if any(item["conversation_id"] == conversation_id for item in alias.evidence)
        ]
        return "\n".join(lines) or "none"

    def _budget_day(self) -> date:
        return datetime.now(self._zone).date()

    @staticmethod
    def _uningested(conversation_id: str) -> IngestReport:
        return IngestReport(
            conversation_id=conversation_id, ingested=False, counts={},
            cost_usd=None, duration_s=0.0,
        )
