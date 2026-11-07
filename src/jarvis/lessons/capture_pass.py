from jarvis.config import JarvisConfig
from jarvis.contracts import Memory, TurnRecord, WorkerTaskRecord
from jarvis.lessons.capture_result import CaptureResult
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.run_result import RunResult


class CapturePass:
    """One Sonnet query at effort low that reads a conversation for preferences and lessons.

    The prompt lists every active candidate and principle with its id, then the notes the owner
    asked Jarvis to keep, then the transcript with turn ids and task markers, each assistant turn
    followed by the ids of the listed rules injected into it. The system prompt is the rendered
    `lessons_capture.md`; the session cap is `lessons.capture_budget_usd`.
    """

    def __init__(self, gateway: ClaudeGateway, store: MemoryStore, config: JarvisConfig):
        self._gateway = gateway
        self._store = store
        self._prompts = PromptLibrary(
            config.paths.config_dir / "prompts", config.paths.data_dir / "run", config.owner.name
        )
        self._owner = config.owner.name
        self._cwd = (config.paths.data_dir / "run" / "lessons").resolve()
        self._max_budget_usd = config.lessons.capture_budget_usd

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
        turns = await self._store.turns.conversation(conversation_id)
        tasks = await self._store.tasks.for_conversation(
            conversation_id, turns[0].t_start, turns[-1].t_end
        )
        rules = [
            memory
            for memory in await self._store.memories.by_kind(["preference", "lesson"])
            if memory.attrs["stage"] != "observation"
        ]
        self._cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            "lessons",
            "low",
            conversation_id,
            system_prompt=self._prompts.file("lessons_capture"),
            cwd=self._cwd,
            max_turns=1,
            max_budget_usd=self._max_budget_usd,
            stateless=True,
        )
        try:
            text, result = await session.text(self._prompt(turns, tasks, rules, notes))
        finally:
            await session.close()
        return JsonReply.parse(text, CaptureResult), result

    def _prompt(
        self,
        turns: list[TurnRecord],
        tasks: list[WorkerTaskRecord],
        rules: list[Memory],
        notes: list[Memory],
    ) -> str:
        rule_lines = [
            f"[{rule.id}] {rule.attrs['stage']} {rule.kind}, about {rule.attrs['about']}, "
            f"scope {', '.join(rule.attrs['scope_tags']) or 'global'}: {rule.text}"
            for rule in rules
        ]
        rule_ids = {rule.id for rule in rules}
        transcript = []
        for turn in turns:
            transcript.append(self._store.transcripts.render([turn], tasks))
            injected = [memory_id for memory_id in turn.injected_ids if memory_id in rule_ids]
            if turn.speaker == "assistant" and injected:
                transcript.append(f"    rules in context: {', '.join(injected)}")
        return (
            "Active rules:\n" + ("\n".join(rule_lines) or "none") + "\n\n"
            f"Notes {self._owner} asked Jarvis to keep:\n{self._store.transcripts.notes(notes)}"
            "\n\nTranscript:\n" + "\n".join(transcript)
        )
