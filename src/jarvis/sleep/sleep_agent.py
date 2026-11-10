import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    HeartbeatRecord,
    MaintenanceFinished,
    Memory,
    MemoryKind,
    MemoryOp,
    TurnRecord,
    WorkerTaskRecord,
)
from jarvis.memory import MemoryStore
from jarvis.memory.transcript_renderer import TranscriptRenderer
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sleep.episode_draft import EpisodeDraft
from jarvis.sleep.escalation_draft import EscalationDraft
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.ingest_report import IngestReport
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.marker_resolver import MarkerResolver
from jarvis.sleep.memory_ops_batch import MemoryOpsBatch
from jarvis.sleep.op_decision import OpDecision
from jarvis.sleep.person_labels import PersonLabels
from jarvis.sleep.sentence_checker import SentenceChecker
from jarvis.sleep.stance_draft import StanceDraft
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

NEIGHBOURS = 10
MIN_COSINE = 0.8
MAX_CONFIDENCE_STEP = 0.2
STANCE_IMPORTANCE = 0.5
REFLECTION_IMPORTANCE = 0.7
RELATED = 8
RELATED_WINDOW = 6
RELATED_KINDS: list[MemoryKind] = ["gist", "fact", "episode", "stance"]
WRITTEN = frozenset({"add", "update"})
UNSUPPORTED = "the conversation leaves open what it refers to."
MARKER_RULE = (
    "A request by the user to remember something states its content as true. A claim that "
    "restates it, with what its words refer to filled in from the transcript, the corrected names "
    "or the related memories, is supported."
)
OWNER = "owner"
SHARED = "shared"
BATCH_PREFIX = "D-"
CLEANED_KEY = "maintenance.task_state_cleaned"
OPEN = frozenset({"queued", "running"})
TASK_STATE = re.compile(
    r"\b(open|running|queued|pending|done|finished|cancelled|completed)\b", re.IGNORECASE
)
TASK_WORD = re.compile(
    r"\b(tasks?|research|worker|questions?|comparison)\b", re.IGNORECASE
)

type Draft = FactDraft | StanceDraft


class _Candidate(NamedTuple):
    """One draft contested by a stored neighbour or by an earlier draft of the same batch."""

    index: int
    draft: Draft
    stored: list[Memory]
    batch: list[int]


class SleepAgent:
    """Sole writer of every memory kind outside preference, lesson and note; ingests conversations.

    One pass is one Sonnet session at effort medium with two queries. The first extracts an
    episode, facts, stances, marker resolutions and escalations from the transcript with its task
    markers, the task records block of the conversation's worker tasks, the conversation's
    remember markers (its `note` memories), the names the lexicon learned during the
    conversation, the presence rollups of the conversation and the uningested heartbeat findings.
    Each marker comes with up to 8 related active gists, facts, episodes and stances,
    `Retriever.related` over its hint and the turns from 6 before its turn to 1 after it.
    `MarkerResolver` gives every marker one valid resolution. The faithfulness step follows: one
    `SentenceChecker` query judges every episode sentence, every fact and the text of every `add`
    and `update` resolution against the transcript, the presence lines, the task records, the
    markers, the corrected names and the related memories under `MARKER_RULE`; a sentence that
    states a task's status leaves the episode before the query and is logged, unsupported
    sentences leave the episode, unsupported facts leave the pass and an unsupported resolution
    becomes `unresolved`. An episode with no sentence left is logged and left out. The episode's
    `attrs.task_ids` lists the conversation's tasks and `attrs.open_task_ids` the queued and
    running ones, both from the records. The first pass after a start runs `strip_task_state` once
    and records it under `maintenance.task_state_cleaned`; later passes skip it.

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
    transaction. The markers themselves stay as the responder wrote them.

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
    ):
        self._gateway = gateway
        self._store = store
        self._bus = bus
        self._escalate = escalate
        self._prompts = PromptLibrary(
            config.paths.config_dir / "prompts", config.paths.data_dir / "run", owner
        )
        self._checker = SentenceChecker(gateway, self._prompts, config.sleep.check_budget_usd)
        self._max_budget_usd = config.sleep.ingest_budget_usd
        self._owner = owner
        self._transcripts = TranscriptRenderer(owner)
        self._resolver = MarkerResolver(owner)
        self._cwd = (config.paths.data_dir / "run" / "sleep").resolve()
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
        self._deferred: dict[str, date] = {}

    async def ingest(self, conversation_id: str) -> IngestReport:
        """Runs one sleep pass over a conversation.

        A pass refused by the daily `sleep_agent` or `verifier` budget writes nothing and leaves
        the conversation uningested. A conversation outside `pending_ingest()`, such as one already
        ingested, is logged and skipped before any Claude call.

        Args:
            conversation_id: The ended conversation.

        Returns:
            The report of the pass.
        """
        started = time.time()
        await self._clean_task_state()
        pending = await self._store.conversations.pending_ingest()
        if conversation_id not in {record.conversation_id for record in pending}:
            logger.info("{} awaits no ingest; the pass is skipped", conversation_id)
            return _uningested(conversation_id)
        if self._deferred.get(conversation_id) == self._budget_day():
            logger.info("Escalation budget spent; {} waits for the next day", conversation_id)
            return _uningested(conversation_id)
        if not await self._gateway.allows("sleep_agent", "verifier"):
            logger.info("Sleep or verifier budget spent; {} stays uningested", conversation_id)
            return _uningested(conversation_id)
        store = self._store
        turns = await store.turns.conversation(conversation_id)
        turn_sources = _turn_sources(turns)
        tasks = await store.tasks.for_conversation(
            conversation_id, turns[0].t_start, turns[-1].t_end
        )
        markers = [
            memory
            for memory in await store.memories.by_kind(["note"])
            if memory.attrs["conversation_id"] == conversation_id
        ]
        related = {
            marker.id: await store.retriever.related(
                _window(marker, turns), RELATED_KINDS, RELATED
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
            f"Related memories:\n{_memory_lines(list(offered.values()))}"
        )
        findings = await store.heartbeats.uningested()
        self._cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "sleep_agent",
            "medium",
            conversation_id,
            system_prompt=self._prompts.file("sleep_ingest"),
            cwd=self._cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
        )
        try:
            text, result = await session.text(
                _ingest_prompt(
                    transcript,
                    self._transcripts.records(tasks, turns),
                    _markers_prompt(markers, related),
                    names,
                    self._transcripts.presence(rollups),
                    findings,
                )
            )
            costs = [result.cost_usd]
            extraction = labels.validated(JsonReply.parse(text, IngestExtraction))
            resolutions = self._resolver.validated(extraction.markers, markers, related)
            episode_text, facts, resolutions = await self._faithful(
                extraction, resolutions, evidence, conversation_id
            )
            by_id = {marker.id: marker for marker in markers}
            resolved = [
                (resolution, self._resolver.op(resolution, by_id, offered, turn_sources))
                for resolution in resolutions
            ]
            drafts: list[Draft] = [*facts, *extraction.stances]
            vectors = (
                await store.embedder.documents([draft.text for draft in drafts])
                if drafts
                else np.empty((0, 0), dtype=np.float32)
            )
            batch = _batch_neighbours(drafts, vectors)
            neighbours = []
            for draft in drafts:
                near = await store.retriever.neighbours(
                    draft.text, _kind(draft), NEIGHBOURS, MIN_COSINE
                )
                neighbours.append([memory for memory, _ in near])
            pairs = list(zip(drafts, neighbours, strict=True))
            contested = [
                _Candidate(index, draft, near, batch[index])
                for index, (draft, near) in enumerate(pairs)
                if near or batch[index]
            ]
            unconditional = [
                index for index, (_, near) in enumerate(pairs) if not near and not batch[index]
            ]
            ops = [op for _, op in resolved if op is not None]
            if episode_text:
                ops.append(
                    _episode(
                        extraction.episode,
                        episode_text,
                        turns,
                        tasks,
                        _episode_source(turns, turn_sources, findings),
                    )
                )
            else:
                logger.warning("Sleep pass over {} keeps no episode sentence", conversation_id)
            if contested:
                text, result = await session.text(
                    f"{self._prompts.text('sleep_ops')}\n\n"
                    f"{_ops_prompt(contested, drafts)}"
                )
                costs.append(result.cost_usd)
                reply = JsonReply.parse(text, MemoryOpsBatch)
                decided, adds = _apply_decisions(
                    reply.decisions, contested, drafts, unconditional, turn_sources
                )
                ops = _one_per_target([*ops, *decided])
                ops += adds
            else:
                ops += [_added(drafts[index], turn_sources) for index in unconditional]
        finally:
            await session.close()
        for draft in extraction.escalate:
            request = EscalationRequest(
                origin_role="sleep_agent",
                origin_job_id=conversation_id,
                question=draft.question,
                evidence=f"{draft.reason}\n\n{transcript}",
                effort="high",
            )
            logger.info(
                "Sleep pass over {} escalates {} to Opus: {} ({})",
                conversation_id,
                request.escalation_id,
                draft.question,
                draft.reason,
            )
            try:
                escalation = await self._escalate(request)
            except RuntimeError as error:
                self._deferred[conversation_id] = self._budget_day()
                logger.warning(
                    "Escalation {} refused; {} waits for the next day: {}",
                    request.escalation_id,
                    conversation_id,
                    error,
                )
                raise
            except Exception as error:
                logger.warning(
                    "Escalation {} failed; {} stays uningested: {}",
                    request.escalation_id,
                    conversation_id,
                    error,
                )
                raise
            costs.append(escalation.cost_usd)
            ops.append(_reflection(draft, escalation, conversation_id))
        counts = dict(Counter(f"{op.kind}.{op.op}" for op in ops))
        cost = sum(cost for cost in costs if cost is not None)
        duration = time.time() - started
        summary = ", ".join(f"{n} {key}" for key, n in counts.items())
        log_text = f"Sleep pass over {conversation_id}: {summary}"
        vectors = await store.embedder.documents(
            [*(op.text for op in ops if op.op in ("add", "update")), log_text]
        )
        async with store.pass_scope(conversation_id, marker="ingested") as scope:
            memory_ids = iter(await scope.apply(ops, "sleep_agent", conversation_id, vectors[:-1]))
            records = []
            for resolution, op in resolved:
                memory_id = None if op is None else next(memory_ids)
                for note_id in resolution.note_ids:
                    records.append(
                        {
                            "note_id": note_id,
                            "outcome": resolution.outcome,
                            "memory_id": memory_id,
                            "reason": resolution.reason,
                        }
                    )
            log = MemoryOp(
                op="add",
                kind="sleep_log",
                target_id=None,
                text=log_text,
                attrs={
                    "counts": counts,
                    "cost_usd": cost,
                    "duration_s": duration,
                    "markers": records,
                },
                importance=0.0,
                confidence=None,
                scope=None,
            )
            await scope.apply([log], "sleep_agent", conversation_id, vectors[-1:])
            await scope.mark_heartbeats_ingested([finding.tick_id for finding in findings])
        self._bus.publish(
            MaintenanceFinished(
                ts=time.time(),
                role="sleep_agent",
                job_id=conversation_id,
                summary=summary,
                cost_usd=cost,
            )
        )
        logger.info("Sleep pass over {}: {} (USD {:.4f})", conversation_id, summary, cost)
        return IngestReport(
            conversation_id=conversation_id,
            ingested=True,
            counts=counts,
            cost_usd=cost,
            duration_s=duration,
        )

    async def _clean_task_state(self):
        """Runs the one-time episode cleanup once, keyed on `CLEANED_KEY`."""
        if await self._store.kv.get(CLEANED_KEY) is not None:
            return
        written = await self._store.memories.strip_task_state()
        await self._store.kv.set(CLEANED_KEY, "1")
        logger.info("Task-state cleanup rewrote {} stored episodes", len(written))

    async def _faithful(
        self,
        extraction: IngestExtraction,
        resolutions: list[MarkerResolution],
        evidence: str,
        conversation_id: str,
    ) -> tuple[str, list[FactDraft], list[MarkerResolution]]:
        kept: list[str] = []
        for sentence in SentenceChecker.split(extraction.episode.text):
            if _reports_task_state(sentence):
                logger.info(
                    "Sleep pass over {} drops task-state sentence: {}", conversation_id, sentence
                )
            else:
                kept.append(sentence)
        written = [resolution.text for resolution in resolutions if resolution.outcome in WRITTEN]
        claims = [*kept, *(draft.text for draft in extraction.facts), *written]
        verdicts = await self._checker.check(claims, evidence, MARKER_RULE, conversation_id)
        for claim, verdict in zip(claims, verdicts, strict=True):
            if not verdict.supported:
                logger.info("Sleep pass over {} drops unsupported claim: {} ({})",
                            conversation_id, claim, verdict.evidence)
        supported = [verdict.supported for verdict in verdicts]
        n_facts = len(kept) + len(extraction.facts)
        episode = " ".join(
            sentence for sentence, ok in zip(kept, supported[: len(kept)], strict=True) if ok
        )
        facts = [
            draft
            for draft, ok in zip(extraction.facts, supported[len(kept) : n_facts], strict=True)
            if ok
        ]
        checks = iter(supported[n_facts:])
        checked = []
        for resolution in resolutions:
            if resolution.outcome in WRITTEN and not next(checks):
                resolution = self._resolver.unresolved(resolution, UNSUPPORTED)
            checked.append(resolution)
        return episode, facts, checked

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


def _uningested(conversation_id: str) -> IngestReport:
    return IngestReport(
        conversation_id=conversation_id,
        ingested=False,
        counts={},
        cost_usd=None,
        duration_s=0.0,
    )


def _reflection(
    draft: EscalationDraft, escalation: EscalationResult, conversation_id: str
) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="reflection",
        target_id=None,
        text=f"{draft.question}\n{escalation.answer}",
        attrs={
            "trigger": "conversation_end",
            "evidence_refs": [conversation_id],
            "escalation_id": escalation.escalation_id,
            "source": "reflection",
        },
        importance=REFLECTION_IMPORTANCE,
        confidence=None,
        scope=None,
    )


def _reports_task_state(sentence: str) -> bool:
    """Returns whether `sentence` states the status of a task."""
    return TASK_WORD.search(sentence) is not None and TASK_STATE.search(sentence) is not None


def _kind(draft: Draft) -> MemoryKind:
    return "fact" if isinstance(draft, FactDraft) else "stance"


def _episode(
    draft: EpisodeDraft,
    text: str,
    turns: list[TurnRecord],
    tasks: list[WorkerTaskRecord],
    source: str,
) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="episode",
        target_id=None,
        text=text,
        attrs={
            "conversation_id": turns[0].conversation_id,
            "t_start": turns[0].t_start,
            "t_end": turns[-1].t_end,
            "n_turns": len(turns),
            "topics": draft.topics,
            "task_ids": [task.task_id for task in tasks],
            "open_task_ids": [task.task_id for task in tasks if task.status in OPEN],
            "source": source,
        },
        importance=draft.importance / 10,
        confidence=None,
        source_turn_ids=[turn.turn_id for turn in turns],
        scope=None,
    )


def _added(draft: Draft, turn_sources: dict[str, str], text: str | None = None) -> MemoryOp:
    if isinstance(draft, FactDraft):
        return MemoryOp(
            op="add",
            kind="fact",
            target_id=None,
            text=text or draft.text,
            attrs={"subject": draft.subject, "source": _draft_source(draft, turn_sources)},
            importance=draft.importance / 10,
            confidence=None,
            source_turn_ids=draft.source_turn_ids,
            scope=None,
            speaker_id=draft.speaker_id,
            subject_id=draft.subject_id,
            visibility=draft.visibility,
        )
    return MemoryOp(
        op="add",
        kind="stance",
        target_id=None,
        text=text or draft.text,
        attrs={
            "topic": draft.topic,
            "evidence_refs": draft.evidence_refs,
            "revisions": 0,
            "challenged_by_user": False,
            "helpful": 0,
            "harmful": 0,
            "source": _draft_source(draft, turn_sources),
        },
        importance=STANCE_IMPORTANCE,
        confidence=draft.confidence,
        source_turn_ids=draft.source_turn_ids,
        scope=None,
        speaker_id=draft.speaker_id,
        subject_id=draft.subject_id,
        visibility=draft.visibility,
    )


def _updated(
    draft: Draft, target: Memory, text: str, turn_sources: dict[str, str]
) -> MemoryOp:
    if isinstance(draft, FactDraft):
        return MemoryOp(
            op="update",
            kind="fact",
            target_id=target.id,
            text=text,
            attrs={"subject": draft.subject, "source": _draft_source(draft, turn_sources)},
            importance=draft.importance / 10,
            confidence=None,
            source_turn_ids=draft.source_turn_ids,
            scope=None,
            speaker_id=draft.speaker_id,
            subject_id=draft.subject_id,
            visibility=draft.visibility,
        )
    evidence_refs = list(dict.fromkeys(target.attrs["evidence_refs"] + draft.evidence_refs))
    return MemoryOp(
        op="update",
        kind="stance",
        target_id=target.id,
        text=text,
        attrs={
            "topic": draft.topic,
            "evidence_refs": evidence_refs,
            "revisions": target.attrs["revisions"] + 1,
            "source": _draft_source(draft, turn_sources),
        },
        importance=None,
        confidence=_revised_confidence(target, draft),
        source_turn_ids=draft.source_turn_ids,
        scope=None,
        speaker_id=draft.speaker_id,
        subject_id=draft.subject_id,
        visibility=draft.visibility,
    )


def _episode_source(
    turns: list[TurnRecord], turn_sources: dict[str, str], findings: list[HeartbeatRecord]
) -> str:
    if any(turn_sources.get(turn.turn_id) == "worker" for turn in turns):
        return "worker"
    if findings:
        return "heartbeat"
    return "conversation"


def _turn_sources(turns: list[TurnRecord]) -> dict[str, str]:
    return {
        turn.turn_id: "worker" if turn.task_id is not None else "conversation"
        for turn in turns
    }


def _draft_source(draft: Draft, turn_sources: dict[str, str]) -> str:
    refs = (
        draft.source_turn_ids
        if isinstance(draft, FactDraft)
        else [*draft.source_turn_ids, *draft.evidence_refs]
    )
    if any(ref.startswith("H-") for ref in refs):
        return "heartbeat"
    if any(turn_sources.get(ref) == "worker" for ref in refs):
        return "worker"
    return "conversation"


def _revised_confidence(target: Memory, draft: StanceDraft) -> float:
    if set(draft.evidence_refs) <= set(target.attrs["evidence_refs"]):
        return target.confidence
    step = draft.confidence - target.confidence
    return target.confidence + max(-MAX_CONFIDENCE_STEP, min(MAX_CONFIDENCE_STEP, step))


def _apply_decisions(
    decisions: list[OpDecision],
    contested: list[_Candidate],
    drafts: list[Draft],
    unconditional: list[int],
    turn_sources: dict[str, str],
) -> tuple[list[MemoryOp], list[MemoryOp]]:
    """Applies the second query's decisions and returns the stored ops and the add ops.

    A batch draft target takes `update` as its merged text and `archive` as a removal; the
    candidate leaves the batch either way. A stored target follows `_decided`. Every draft left
    in the batch becomes one add op with its final text.
    """
    kept = set(unconditional)
    removed: set[int] = set()
    texts: dict[int, str] = {}
    ops: list[MemoryOp] = []
    for decision in _one_per_candidate(decisions):
        if not 0 <= decision.candidate_index < len(contested):
            logger.warning("Sleep decision names absent candidate {}", decision.candidate_index)
            continue
        candidate = contested[decision.candidate_index]
        if decision.op == "add":
            kept.add(candidate.index)
            continue
        if decision.op == "none":
            continue
        target = _batch_target(decision, candidate)
        if target is not None:
            if decision.op == "update":
                texts[target] = decision.text or candidate.draft.text
            else:
                removed.add(target)
            continue
        op = _decided(decision, candidate, turn_sources)
        if op is not None:
            ops.append(op)
    adds = [
        _added(drafts[index], turn_sources, texts.get(index))
        for index in sorted(kept - removed)
    ]
    return ops, adds


def _decided(
    decision: OpDecision, candidate: _Candidate, turn_sources: dict[str, str]
) -> MemoryOp | None:
    targets = {memory.id: memory for memory in candidate.stored}
    if decision.target_id not in targets:
        logger.warning(
            "Sleep decision targets {}, outside the neighbours of candidate {}",
            decision.target_id,
            candidate.index,
        )
        return None
    if decision.op == "archive":
        return MemoryOp(
            op="archive",
            kind=_kind(candidate.draft),
            target_id=decision.target_id,
            text=None,
            importance=None,
            confidence=None,
            scope=None,
        )
    return _updated(
        candidate.draft,
        targets[decision.target_id],
        decision.text or candidate.draft.text,
        turn_sources,
    )


def _batch_target(decision: OpDecision, candidate: _Candidate) -> int | None:
    if decision.target_id is None or not decision.target_id.startswith(BATCH_PREFIX):
        return None
    try:
        index = int(decision.target_id.removeprefix(BATCH_PREFIX))
    except ValueError:
        logger.warning("Sleep decision names malformed draft {}", decision.target_id)
        return None
    if index in candidate.batch:
        return index
    logger.warning(
        "Sleep decision targets {}, outside the neighbours of candidate {}",
        decision.target_id,
        candidate.index,
    )
    return None


def _batch_neighbours(drafts: list[Draft], vectors: np.ndarray) -> dict[int, list[int]]:
    """Returns, per draft, the earlier drafts of the same kind within cosine `MIN_COSINE`."""
    near: dict[int, list[int]] = {}
    for index, draft in enumerate(drafts):
        scored = [
            (_cosine(vectors[earlier], vectors[index]), earlier)
            for earlier in range(index)
            if _kind(drafts[earlier]) == _kind(draft)
        ]
        scored.sort(reverse=True)
        near[index] = [
            earlier for cosine, earlier in scored[:NEIGHBOURS] if cosine >= MIN_COSINE
        ]
    return near


def _cosine(left: np.ndarray, right: np.ndarray) -> float:
    return float(left @ right / (np.linalg.norm(left) * np.linalg.norm(right)))


def _one_per_candidate(decisions: list[OpDecision]) -> list[OpDecision]:
    kept = []
    candidates = set()
    for decision in decisions:
        if decision.candidate_index in candidates:
            logger.warning(
                "Sleep decision {} of candidate {} dropped; an earlier decision names it",
                decision.op,
                decision.candidate_index,
            )
            continue
        candidates.add(decision.candidate_index)
        kept.append(decision)
    return kept


def _one_per_target(ops: list[MemoryOp]) -> list[MemoryOp]:
    kept = []
    targets = set()
    for op in ops:
        if op.target_id in targets:
            logger.warning(
                "Sleep decision {} of {} dropped; an earlier decision targets it",
                op.op,
                op.target_id,
            )
            continue
        if op.target_id is not None:
            targets.add(op.target_id)
        kept.append(op)
    return kept


def _window(marker: Memory, turns: list[TurnRecord]) -> str:
    index = next(i for i, turn in enumerate(turns) if turn.turn_id == marker.attrs["turn_id"])
    lines = [turn.text for turn in turns[max(0, index - RELATED_WINDOW) : index + 2]]
    hint = marker.attrs.get("hint")
    return "\n".join([hint, *lines] if hint else lines)


def _memory_lines(memories: list[Memory]) -> str:
    return "\n".join(f"[{memory.id}] {memory.kind}: {memory.text}" for memory in memories) or "none"


def _markers_prompt(markers: list[Memory], related: dict[str, list[Memory]]) -> str:
    blocks = []
    for marker in markers:
        attrs = marker.attrs
        hint = f', hint "{attrs["hint"]}"' if attrs.get("hint") else ""
        lines = [
            f'[{marker.id}] turn {attrs["turn_id"]}, about {attrs["about"]}{hint}: '
            f'"{attrs["quote"]}"'
        ]
        lines += [
            f"    related [{memory.id}] {memory.kind}: {memory.text}"
            for memory in related[marker.id]
        ]
        blocks.append("\n".join(lines))
    return "\n".join(blocks) or "none"


def _ingest_prompt(
    transcript: str,
    records: str,
    markers: str,
    names: str,
    presence: str,
    findings: list[HeartbeatRecord],
) -> str:
    heartbeat = "\n".join(
        f"[{finding.tick_id}] {finding.page}: {finding.summary}" for finding in findings
    )
    return (
        f"Transcript:\n{transcript}\n\n"
        f"Task records, one line per worker task:\n{records}\n\n"
        f"Remember markers, each with the memories related to the talk around it:\n{markers}\n\n"
        f"Names corrected during the conversation, heard form first:\n{names}\n\n"
        f"Presence during the conversation, one line per minute:\n{presence}\n\n"
        f"Heartbeat findings awaiting ingest:\n{heartbeat or 'none'}"
    )


def _ops_prompt(contested: list[_Candidate], drafts: list[Draft]) -> str:
    blocks = []
    for index, candidate in enumerate(contested):
        draft = candidate.draft
        if isinstance(draft, FactDraft):
            head = f"[{index}] fact about {draft.subject}: {draft.text}"
        else:
            evidence = ", ".join(draft.evidence_refs)
            head = (
                f"[{index}] stance on {draft.topic}, confidence {draft.confidence:.2f}, "
                f"evidence {evidence}: {draft.text}"
            )
        lines = [head]
        lines += [
            f"    existing [{memory.id}] confidence {memory.confidence:.2f}: {memory.text}"
            for memory in candidate.stored
        ]
        lines += [
            f"    earlier draft [{BATCH_PREFIX}{earlier}] {_draft_line(drafts[earlier])}"
            for earlier in candidate.batch
        ]
        blocks.append("\n".join(lines))
    return "Candidates:\n" + "\n".join(blocks)


def _draft_line(draft: Draft) -> str:
    if isinstance(draft, FactDraft):
        return f"fact about {draft.subject}: {draft.text}"
    return f"stance on {draft.topic}: {draft.text}"
