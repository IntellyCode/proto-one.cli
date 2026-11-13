import time
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    MaintenanceFinished,
    Memory,
    MemoryKind,
    MemoryOp,
)
from jarvis.lessons.capture_pass import CapturePass
from jarvis.lessons.nightly_pass import LessonsNightlyPass
from jarvis.lessons.observation_draft import ObservationDraft
from jarvis.lessons.promotion_policy import PromotionPolicy
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.lessons.rule_writer import RuleWriter, principle_id
from jarvis.lessons.weekly_pass import LessonsWeeklyPass
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult

KINDS: list[MemoryKind] = ["preference", "lesson"]
LESSON_NOTES = frozenset({"preference", "correction"})
AUTHOR = "consolidator:capture"
OBSERVATION_IMPORTANCE = 0.5
RULE_IMPORTANCE = 0.8
CANDIDATE_CONFIDENCE = 0.8


class LessonsConsolidator:
    """Sole writer of `preference` and `lesson` memories, through observation, candidate, principle.

    A capture pass over an ended conversation writes each observation `CapturePass` returns for a
    turn of the owner as a memory with `attrs.stage="observation"`. The conversation's notes about
    a preference or a correction go into the capture input; an observation naming one of them in
    `note_id` is explicit and takes the note's quote and turn id. Of the observations naming one
    note the first is kept, and a turn with a note-derived observation keeps that one alone. An
    observation that matches an active rule joins the rule's evidence in
    `attrs.observation_ids` and counts as support or as a contradiction. An explicit observation
    phrased as a general rule that matches no rule creates a candidate at confidence 0.8. An
    observation with a `target` (the owner's reaction to a System 2 thought, or a correction that
    System 2 missed) takes the scope tag `reflection` and carries `thought_id` and `target`; its
    rules are System 2's rules. A thought label of a `voiced` or `absorbed` thought of the
    conversation goes to `ThoughtStore.set_outcome` inside the pass transaction. `applied` and
    `violated` labels count into `times_applied` and `times_violated`; retracted rules retire with
    `retired_reason="user_retracted"`. `PromotionPolicy` then promotes and demotes.

    Each change to a rule supersedes its row; the stable id of a rule is the id of its first row,
    and every later row carries it in `attrs.principle_id`. Every stage change appends a
    `PrincipleRevision` under the stable id. Once the capture query has returned, every write of
    the pass and the conversation's `captured_ts` commit together in one `pass_scope` transaction.

    `nightly` and `weekly` run the scheduled passes: recurring observations become inferred
    candidates, promoted rules get their general wording, and the weekly review rewords, adds
    examples, merges, splits and retires rules from evidence; Sonnet writes, Haiku checks each new
    text against the quoted observations, and Opus takes each flagged item alone.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        bus: EventBus,
        owner: OwnerName,
        config: JarvisConfig,
        escalate: Callable[[EscalationRequest], Awaitable[EscalationResult]] | None = None,
    ) -> None:
        self._gateway = gateway
        self._store = store
        self._bus = bus
        self._capture_pass = CapturePass(gateway, store, owner, config)
        self._writer = RuleWriter(
            store, PromotionPolicy(config.lessons), config.claude.roles["lessons"]
        )
        self._nightly_pass = LessonsNightlyPass(
            gateway, store, bus, owner, config, self._writer, escalate
        )
        self._weekly_pass = LessonsWeeklyPass(
            gateway, store, bus, owner, config, self._writer, escalate
        )
        self._owner = owner

    async def nightly(self) -> None:
        """Runs the nightly pass."""
        await self._nightly_pass.run()

    async def weekly(self) -> None:
        """Runs the weekly review."""
        await self._weekly_pass.run()

    async def capture(self, conversation_id: str) -> None:
        """Runs one capture pass over a conversation.

        Turns spoken off the record, the source turns of forgotten memories and the notes written
        from them are left out. A pass refused by the daily `lessons` budget writes nothing and
        leaves the conversation uncaptured.
        """
        if not await self._gateway.allows("lessons"):
            logger.info("Lessons budget spent; {} stays uncaptured", conversation_id)
            return
        memories = self._store.memories
        turns = await self._store.turns.on_record(conversation_id)
        speakers = {turn.turn_id: turn.speaker for turn in turns}
        notes = {
            note.id: note
            for note in await memories.by_kind(["note"])
            if note.attrs["conversation_id"] == conversation_id
            and note.attrs["about"] in LESSON_NOTES
            and note.attrs["turn_id"] in speakers
        }
        result, run = await self._capture_pass.run(conversation_id, list(notes.values()))
        now = time.time()
        rules = {
            memory.id: memory
            for memory in await memories.by_kind(KINDS)
            if RuleAttrs.of(memory).stage != "observation"
        }
        thoughts = {
            thought.thought_id: thought
            for thought in await self._store.thoughts.for_conversation(conversation_id)
        }
        drafts = [
            _reflection_scoped(draft)
            for draft in _from_notes(result.observations, notes)
            if speakers.get(draft.turn_id) == "user"
        ]
        async with self._store.pass_scope(conversation_id, marker="captured") as scope:
            observation_ids = await scope.apply(
                [_observation(draft, rules, conversation_id) for draft in drafts],
                "lessons",
                conversation_id,
            )

            attrs = {rule_id: RuleAttrs.of(rule) for rule_id, rule in rules.items()}
            changed: dict[str, None] = {}
            supported: dict[str, None] = {}
            created = []
            for draft, observation_id in zip(drafts, observation_ids, strict=True):
                rule_id = draft.matches_rule_id
                if rule_id in rules:
                    rule_attrs = attrs[rule_id]
                    rule_attrs.observation_ids = [*rule_attrs.observation_ids, observation_id]
                    if draft.relation == "contradicts":
                        rule_attrs.contradictions_open += 1
                        rule_attrs.harmful += 1
                    else:
                        if draft.explicit:
                            rule_attrs.explicit_support += 1
                        else:
                            rule_attrs.inferred_support += 1
                        rule_attrs.last_support_ts = now
                        supported[rule_id] = None
                    changed[rule_id] = None
                elif draft.explicit and draft.general_rule_text:
                    created.append((draft, observation_id))
            for rule_id in supported:
                attrs[rule_id].n_sessions += 1
            for label in result.labels:
                if label.rule_id in rules and speakers.get(label.turn_id) == "assistant":
                    rule_attrs = attrs[label.rule_id]
                    if label.label == "applied":
                        rule_attrs.times_applied += 1
                        rule_attrs.helpful += 1
                        changed[label.rule_id] = None
                    elif label.label == "violated":
                        rule_attrs.times_violated += 1
                        rule_attrs.last_violated_ts = now
                        changed[label.rule_id] = None
            retractions = {
                retraction.rule_id: retraction
                for retraction in result.retractions
                if retraction.rule_id in rules
            }
            for rule_id in retractions:
                attrs[rule_id].retired_reason = "user_retracted"
                attrs[rule_id].version += 1
                changed[rule_id] = None

            candidates = [
                _candidate(draft, observation_id, now) for draft, observation_id in created
            ]
            updates = [
                MemoryOp(
                    op="update",
                    kind=rules[rule_id].kind,
                    target_id=rule_id,
                    text=None,
                    attrs={**attrs[rule_id].stored(), "principle_id": principle_id(rules[rule_id])},
                    importance=None,
                    confidence=None,
                    scope=None,
                )
                for rule_id in changed
            ]
            ids = await scope.apply(candidates + updates, "lessons", conversation_id)
            current = dict(zip(changed, ids[len(candidates):], strict=True))
            for (_, observation_id), candidate, candidate_id in zip(
                created, candidates, ids, strict=False
            ):
                await self._writer.revise(
                    scope, candidate_id, "create", 1, "explicit general statement", None,
                    candidate.text, candidate.attrs, [observation_id], now, conversation_id,
                    author=AUTHOR, effort="low",
                )
            for rule_id, retraction in retractions.items():
                rule = rules[rule_id]
                await self._writer.revise(
                    scope, principle_id(rule), "retire", attrs[rule_id].version,
                    f'{self._owner.label} retracted it: "{retraction.quote}"', rule, rule.text,
                    attrs[rule_id].stored(),
                    [], now, conversation_id,
                    author=AUTHOR, effort="low",
                )
            await scope.apply(
                [
                    MemoryOp(
                        op="archive",
                        kind=rules[rule_id].kind,
                        target_id=current[rule_id],
                        text=None,
                        importance=None,
                        confidence=None,
                        scope=None,
                    )
                    for rule_id in retractions
                ],
                "lessons",
                conversation_id,
            )
            n_changes = await self._writer.promote(
                scope, conversation_id, now, author=AUTHOR, effort="low"
            )
            labelled = [
                label
                for label in result.thought_labels
                if label.thought_id in thoughts
                and thoughts[label.thought_id].fate in ("voiced", "absorbed")
            ]
            for label in labelled:
                await self._store.thoughts.set_outcome(
                    label.thought_id, label.outcome, label.target
                )
        summary = (
            f"Took {len(drafts)} observations from the conversation, drafted {len(created)} "
            f"candidate lessons, made {n_changes} stage changes, retired {len(retractions)} "
            f"and labelled {len(labelled)} thoughts."
        )
        self._bus.publish(
            MaintenanceFinished(
                ts=time.time(),
                role="lessons",
                job_id=conversation_id,
                summary=summary,
                cost_usd=run.cost_usd,
            )
        )
        logger.info("Lessons capture over {}: {}", conversation_id, summary)

def _reflection_scoped(draft: ObservationDraft) -> ObservationDraft:
    if draft.target is None:
        return draft
    return draft.model_copy(update={"scope_tags": ["reflection"]})


def _from_notes(
    observations: list[ObservationDraft], notes: dict[str, Memory]
) -> list[ObservationDraft]:
    noted: dict[str, ObservationDraft] = {}
    for draft in observations:
        note = notes.get(draft.note_id)
        if note is not None and note.id not in noted:
            noted[note.id] = draft.model_copy(
                update={
                    "quote": note.attrs["quote"],
                    "turn_id": note.attrs["turn_id"],
                    "explicit": True,
                }
            )
    for note_id in notes.keys() - noted.keys():
        logger.warning("Capture reply carries no observation for note {}", note_id)
    noted_turns = {draft.turn_id for draft in noted.values()}
    others = [
        draft
        for draft in observations
        if draft.note_id not in notes and draft.turn_id not in noted_turns
    ]
    return [*noted.values(), *others]


def _observation(
    draft: ObservationDraft, rules: dict[str, Memory], conversation_id: str
) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind=draft.kind,
        target_id=None,
        text=draft.quote,
        attrs=RuleAttrs(
            stage="observation",
            explicit=draft.explicit,
            about=draft.about,
            scope_tags=draft.scope_tags,
            version=1,
            quote=draft.quote,
            turn_id=draft.turn_id,
            polarity=draft.polarity,
            what_went_wrong=draft.what_went_wrong,
            error_class=draft.error_class,
            thought_id=draft.thought_id,
            target=draft.target,
            relation=draft.relation if draft.matches_rule_id in rules else None,
            conversation_id=conversation_id,
        ).stored(),
        importance=OBSERVATION_IMPORTANCE,
        confidence=None,
        source_turn_ids=[draft.turn_id],
        scope=None,
    )


def _candidate(draft: ObservationDraft, observation_id: str, now: float) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind=draft.kind,
        target_id=None,
        text=draft.general_rule_text,
        attrs=RuleAttrs(
            stage="candidate",
            explicit=True,
            about=draft.about,
            scope_tags=draft.scope_tags,
            version=1,
            quote=draft.quote,
            turn_id=draft.turn_id,
            polarity=draft.polarity,
            what_went_wrong=draft.what_went_wrong,
            error_class=draft.error_class,
            rule_reason=None,
            examples=[],
            observation_ids=[observation_id],
            explicit_support=1,
            inferred_support=0,
            n_sessions=1,
            first_seen_ts=now,
            last_support_ts=now,
            times_applied=0,
            times_violated=0,
            last_violated_ts=None,
            helpful=0,
            harmful=0,
            contradictions_open=0,
            retired_reason=None,
        ).stored(),
        importance=RULE_IMPORTANCE,
        confidence=CANDIDATE_CONFIDENCE,
        source_turn_ids=[draft.turn_id],
        scope=None,
    )
