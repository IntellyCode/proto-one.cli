import time
from typing import Any, Literal

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    MaintenanceFinished,
    Memory,
    MemoryOp,
    PrincipleRevision,
)
from jarvis.ids import new_id
from jarvis.lessons.capture_pass import CapturePass
from jarvis.lessons.observation_draft import ObservationDraft
from jarvis.lessons.promotion_policy import PromotionPolicy
from jarvis.memory import MemoryStore
from jarvis.memory.pass_scope import PassScope
from jarvis.people.owner_name import OwnerName
from jarvis.sdk import ClaudeGateway

KINDS: list[Any] = ["preference", "lesson"]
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
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        store: MemoryStore,
        bus: EventBus,
        owner: OwnerName,
        config: JarvisConfig,
    ):
        self._gateway = gateway
        self._store = store
        self._bus = bus
        self._capture_pass = CapturePass(gateway, store, owner, config)
        self._policy = PromotionPolicy(config.lessons)
        self._model = config.claude.roles["lessons"]
        self._owner = owner

    async def capture(self, conversation_id: str):
        """Runs one capture pass over a conversation.

        A pass refused by the daily `lessons` budget writes nothing and leaves the conversation
        uncaptured.
        """
        if not await self._gateway.allows("lessons"):
            logger.info("Lessons budget spent; {} stays uncaptured", conversation_id)
            return
        memories = self._store.memories
        notes = {
            note.id: note
            for note in await memories.by_kind(["note"])
            if note.attrs["conversation_id"] == conversation_id
            and note.attrs["about"] in LESSON_NOTES
        }
        result, run = await self._capture_pass.run(conversation_id, list(notes.values()))
        now = time.time()
        turns = await self._store.turns.conversation(conversation_id)
        speakers = {turn.turn_id: turn.speaker for turn in turns}
        rules = {
            memory.id: memory
            for memory in await memories.by_kind(KINDS)
            if memory.attrs["stage"] != "observation"
        }
        thoughts = {
            thought.thought_id: thought
            for thought in await self._store.thoughts.for_conversation(conversation_id)
        }
        drafts = [
            _scoped(draft)
            for draft in _from_notes(result.observations, notes)
            if speakers.get(draft.turn_id) == "user"
        ]
        async with self._store.pass_scope(conversation_id, marker="captured") as scope:
            observation_ids = await scope.apply(
                [_observation(draft, rules) for draft in drafts], "lessons", conversation_id
            )

            attrs = {rule_id: dict(rule.attrs) for rule_id, rule in rules.items()}
            changed: dict[str, None] = {}
            supported: dict[str, None] = {}
            created = []
            for draft, observation_id in zip(drafts, observation_ids, strict=True):
                rule_id = draft.matches_rule_id
                if rule_id in rules:
                    rule_attrs = attrs[rule_id]
                    rule_attrs["observation_ids"] = [*rule_attrs["observation_ids"], observation_id]
                    if draft.relation == "contradicts":
                        rule_attrs["contradictions_open"] += 1
                        rule_attrs["harmful"] += 1
                    else:
                        support = "explicit_support" if draft.explicit else "inferred_support"
                        rule_attrs[support] += 1
                        rule_attrs["last_support_ts"] = now
                        supported[rule_id] = None
                    changed[rule_id] = None
                elif draft.explicit and draft.general_rule_text:
                    created.append((draft, observation_id))
            for rule_id in supported:
                attrs[rule_id]["n_sessions"] += 1
            for label in result.labels:
                if label.rule_id in rules and speakers.get(label.turn_id) == "assistant":
                    rule_attrs = attrs[label.rule_id]
                    if label.label == "applied":
                        rule_attrs["times_applied"] += 1
                        rule_attrs["helpful"] += 1
                        changed[label.rule_id] = None
                    elif label.label == "violated":
                        rule_attrs["times_violated"] += 1
                        rule_attrs["last_violated_ts"] = now
                        changed[label.rule_id] = None
            retractions = {
                retraction.rule_id: retraction
                for retraction in result.retractions
                if retraction.rule_id in rules
            }
            for rule_id in retractions:
                attrs[rule_id]["retired_reason"] = "user_retracted"
                attrs[rule_id]["version"] += 1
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
                    attrs={**attrs[rule_id], "principle_id": _principle_id(rules[rule_id])},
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
                await self._revise(
                    scope, candidate_id, "create", 1, "explicit general statement", None,
                    candidate.text, candidate.attrs, [observation_id], now, conversation_id,
                )
            for rule_id, retraction in retractions.items():
                rule = rules[rule_id]
                await self._revise(
                    scope, _principle_id(rule), "retire", attrs[rule_id]["version"],
                    f'{self._owner.label} retracted it: "{retraction.quote}"', rule, rule.text,
                    attrs[rule_id],
                    [], now, conversation_id,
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
            n_changes = await self._promote(scope, conversation_id, now)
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
            f"{len(drafts)} observations, {len(created)} candidates, "
            f"{n_changes} stage changes, {len(retractions)} retired, "
            f"{len(labelled)} thoughts labelled"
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

    async def _promote(self, scope: PassScope, conversation_id: str, now: float) -> int:
        active = await self._store.memories.by_kind(KINDS)
        rules = {memory.id: memory for memory in active if memory.attrs["stage"] != "observation"}
        observations = [memory for memory in active if memory.attrs["stage"] == "observation"]
        changes = self._policy.changes(list(rules.values()), observations, now)
        ops = [
            MemoryOp(
                op="update",
                kind=rules[change.rule_id].kind,
                target_id=change.rule_id,
                text=None,
                attrs={
                    "stage": change.stage,
                    "version": rules[change.rule_id].attrs["version"] + 1,
                    "principle_id": _principle_id(rules[change.rule_id]),
                },
                importance=None,
                confidence=change.confidence,
                scope=None,
            )
            for change in changes
        ]
        await scope.apply(ops, "lessons", conversation_id)
        for change, op in zip(changes, ops, strict=True):
            rule = rules[change.rule_id]
            await self._revise(
                scope, _principle_id(rule), change.op, op.attrs["version"], change.reason, rule,
                rule.text, {**rule.attrs, **op.attrs}, change.observation_ids, now,
                conversation_id,
            )
        return len(changes)

    async def _revise(
        self,
        scope: PassScope,
        principle_id: str,
        op: Literal["create", "promote", "demote", "retire"],
        version: int,
        reason: str,
        before: Memory | None,
        new_text: str | None,
        new_attrs: dict[str, Any],
        observation_ids: list[str],
        now: float,
        run_id: str,
    ):
        await scope.append_revision(
            PrincipleRevision(
                rev_id=new_id("R"),
                principle_id=principle_id,
                version=version,
                op=op,
                author=AUTHOR,
                model=self._model,
                effort="low",
                reason=reason,
                old_text=None if before is None else before.text,
                new_text=new_text,
                old_attrs=None if before is None else before.attrs,
                new_attrs=new_attrs,
                parent_ids=[],
                observation_ids=observation_ids,
                ts=now,
                run_id=run_id,
            )
        )
        logger.info("Rule {} revision {}: {} ({})", principle_id, version, op, reason)


def _principle_id(rule: Memory) -> str:
    return rule.attrs.get("principle_id", rule.id)


def _scoped(draft: ObservationDraft) -> ObservationDraft:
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


def _observation(draft: ObservationDraft, rules: dict[str, Memory]) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind=draft.kind,
        target_id=None,
        text=draft.quote,
        attrs={
            "stage": "observation",
            "explicit": draft.explicit,
            "about": draft.about,
            "scope_tags": draft.scope_tags,
            "version": 1,
            "quote": draft.quote,
            "turn_id": draft.turn_id,
            "polarity": draft.polarity,
            "what_went_wrong": draft.what_went_wrong,
            "error_class": draft.error_class,
            "thought_id": draft.thought_id,
            "target": draft.target,
            "relation": draft.relation if draft.matches_rule_id in rules else None,
        },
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
        attrs={
            "stage": "candidate",
            "explicit": True,
            "about": draft.about,
            "scope_tags": draft.scope_tags,
            "version": 1,
            "quote": draft.quote,
            "turn_id": draft.turn_id,
            "polarity": draft.polarity,
            "what_went_wrong": draft.what_went_wrong,
            "error_class": draft.error_class,
            "rule_reason": None,
            "examples": [],
            "observation_ids": [observation_id],
            "explicit_support": 1,
            "inferred_support": 0,
            "n_sessions": 1,
            "first_seen_ts": now,
            "last_support_ts": now,
            "times_applied": 0,
            "times_violated": 0,
            "last_violated_ts": None,
            "helpful": 0,
            "harmful": 0,
            "contradictions_open": 0,
            "retired_reason": None,
        },
        importance=RULE_IMPORTANCE,
        confidence=CANDIDATE_CONFIDENCE,
        source_turn_ids=[draft.turn_id],
        scope=None,
    )
