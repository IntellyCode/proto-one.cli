from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Memory, Person, TurnRecord, WorkerTaskRecord
from jarvis.lessons.capture_result import CaptureResult
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER
from jarvis.memory.stored_thought import StoredThought
from jarvis.memory.transcript_renderer import TranscriptRenderer
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.one_shot import OneShot
from jarvis.sdk.run_result import RunResult


class CapturePass:
    """One Sonnet query at effort low that reads a conversation for preferences and lessons.

    The prompt lists every active candidate and principle with its id, then the thoughts System 2
    passed in the conversation, one line each with its level, its fate and the turn that voiced
    it, then the notes the owner asked Jarvis to keep, then the transcript with turn ids and task
    markers. An assistant turn is followed by the ids of the listed rules injected into it and by
    the ids of the thoughts injected into it; a turn with no thought line had no thought in
    context. The transcript holds the owner's turns and the assistant turns that answer the owner;
    a turn of no person is the owner's. The system prompt is the rendered `lessons_capture.md`;
    the session cap is `lessons.capture_budget_usd`.

    Turns spoken off the record are left out.
    """

    def __init__(
        self, gateway: ClaudeGateway, store: MemoryStore, owner: OwnerName, config: JarvisConfig
    ) -> None:
        self._store = store
        prompts = PromptLibrary(
            config.paths.config_dir / "prompts",
            config.paths.data_dir / "run",
            owner,
            config.listen.name,
        )
        self._owner = owner
        self._transcripts = TranscriptRenderer(owner)
        self._capture = OneShot(
            gateway,
            "lessons",
            lambda: prompts.file("lessons_capture"),
            (config.paths.data_dir / "run" / "lessons").resolve(),
            config.lessons.capture_budget_usd,
            "low",
        )

    async def run(
        self, conversation_id: str, notes: list[Memory]
    ) -> tuple[CaptureResult, RunResult]:
        """Runs the capture query over one conversation.

        Args:
            conversation_id: The ended conversation.
            notes: The conversation's notes for the consolidator, each listed with its id.

        Returns:
            The validated reply and the `RunResult` of the query.
        """
        turns = await self._store.turns.on_record(conversation_id)
        if not turns:
            logger.info("Conversation {} was off the record; nothing ingested", conversation_id)
            await self._store.conversations.mark_captured(conversation_id)
            return (
                CaptureResult(observations=[], labels=[], retractions=[]),
                RunResult(
                    session_id=conversation_id, num_turns=0, cost_usd=0.0,
                    stop_reason=None, is_error=False, result=None,
                ),
            )
        tasks = await self._store.tasks.for_conversation(
            conversation_id, turns[0].t_start, turns[-1].t_end
        )
        rules = [
            memory
            for memory in await self._store.memories.by_kind(["preference", "lesson"])
            if RuleAttrs.of(memory).stage != "observation"
        ]
        persons = await self._store.persons.persons()
        thoughts = await self._store.thoughts.for_conversation(conversation_id)
        return await self._capture.ask(
            self._prompt(turns, tasks, rules, thoughts, notes, persons),
            CaptureResult,
            conversation_id,
        )

    def _prompt(
        self,
        turns: list[TurnRecord],
        tasks: list[WorkerTaskRecord],
        rules: list[Memory],
        thoughts: list[StoredThought],
        notes: list[Memory],
        persons: list[Person],
    ) -> str:
        rule_lines = [_rule_line(rule) for rule in rules]
        rule_ids = {rule.id for rule in rules}
        thought_ids = {thought.thought_id for thought in thoughts}
        transcript = []
        for turn in turns:
            if (turn.addressee_id if turn.speaker == "assistant" else turn.person_id) not in (
                None,
                OWNER,
            ):
                continue
            transcript.append(self._transcripts.render([turn], tasks, persons=persons))
            injected = [memory_id for memory_id in turn.injected_ids if memory_id in rule_ids]
            if turn.speaker == "assistant" and injected:
                transcript.append(f"    rules in context: {', '.join(injected)}")
            passed = [memory_id for memory_id in turn.injected_ids if memory_id in thought_ids]
            if turn.speaker == "assistant" and passed:
                transcript.append(f"    thoughts in context: {', '.join(passed)}")
        return (
            "Active rules:\n" + ("\n".join(rule_lines) or "none") + "\n\n"
            "Thoughts System 2 passed:\n"
            + ("\n".join(_thought_line(thought) for thought in thoughts) or "none")
            + "\n\n"
            f"Notes {self._owner.label} asked to keep:\n{self._transcripts.notes(notes)}"
            "\n\nTranscript:\n" + "\n".join(transcript)
        )


def _rule_line(rule: Memory) -> str:
    attrs = RuleAttrs.of(rule)
    return (
        f"[{rule.id}] {attrs.stage} {rule.kind}, about {attrs.about}, "
        f"scope {', '.join(attrs.scope_tags) or 'global'}: {rule.text}"
    )


def _thought_line(thought: StoredThought) -> str:
    fate = thought.fate
    if thought.voiced_turn_id is not None:
        fate += f" in turn {thought.voiced_turn_id}"
    grounds = "" if thought.grounds is None else f" (grounds: {thought.grounds})"
    return f"[{thought.thought_id}] {thought.level}, {fate}: {thought.text}{grounds}"
