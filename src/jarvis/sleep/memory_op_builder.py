from jarvis.contracts import (
    HeartbeatRecord,
    Memory,
    MemoryKind,
    MemoryOp,
    TurnRecord,
    WorkerTaskRecord,
)
from jarvis.sleep.contested_draft import Draft
from jarvis.sleep.episode_draft import EpisodeDraft
from jarvis.sleep.escalation_draft import EscalationDraft
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.stance_draft import StanceDraft
from jarvis.workers.escalation_result import EscalationResult

STANCE_IMPORTANCE = 0.5
REFLECTION_IMPORTANCE = 0.7
MAX_CONFIDENCE_STEP = 0.2
OPEN = frozenset({"queued", "running"})


class MemoryOpBuilder:
    """Turns drafts, episodes and escalation answers into `MemoryOp`s with source and confidence."""

    @staticmethod
    def reflection(
        draft: EscalationDraft, escalation: EscalationResult, conversation_id: str
    ) -> MemoryOp:
        """Returns the `reflection` add op that stores an escalation's question and answer."""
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

    @staticmethod
    def kind(draft: Draft) -> MemoryKind:
        """Returns the memory kind of a fact or stance draft."""
        return "fact" if isinstance(draft, FactDraft) else "stance"

    @staticmethod
    def episode(
        draft: EpisodeDraft,
        text: str,
        turns: list[TurnRecord],
        tasks: list[WorkerTaskRecord],
        source: str,
    ) -> MemoryOp:
        """Returns the `episode` add op of a kept episode text.

        Args:
            draft: The episode proposed by the ingest query.
            text: The sentences the faithfulness check kept.
            turns: The conversation's turns.
            tasks: The conversation's worker tasks.
            source: The source of the episode, from `episode_source`.
        """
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

    @staticmethod
    def added(
        draft: Draft, turn_sources: dict[str, str], text: str | None = None
    ) -> MemoryOp:
        """Returns the add op of a fact or stance draft, with `text` when one is given."""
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

    @staticmethod
    def updated(
        draft: Draft, target: Memory, text: str, turn_sources: dict[str, str]
    ) -> MemoryOp:
        """Returns the update op of a fact or stance draft over its stored `target`."""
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

    @staticmethod
    def episode_source(
        turns: list[TurnRecord],
        turn_sources: dict[str, str],
        findings: list[HeartbeatRecord],
    ) -> str:
        """Returns `worker`, `heartbeat` or `conversation` for an episode."""
        if any(turn_sources.get(turn.turn_id) == "worker" for turn in turns):
            return "worker"
        if findings:
            return "heartbeat"
        return "conversation"

    @staticmethod
    def turn_sources(turns: list[TurnRecord]) -> dict[str, str]:
        """Returns the source of each turn, `worker` for a turn that delivered a worker answer."""
        return {
            turn.turn_id: "worker" if turn.task_id is not None else "conversation"
            for turn in turns
        }

    @staticmethod
    def archived(draft: Draft, target_id: str) -> MemoryOp:
        """Returns the archive op that retires the memory `target_id`."""
        return MemoryOp(
            op="archive",
            kind=MemoryOpBuilder.kind(draft),
            target_id=target_id,
            text=None,
            importance=None,
            confidence=None,
            scope=None,
        )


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
