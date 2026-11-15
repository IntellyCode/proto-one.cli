from datetime import datetime
from zoneinfo import ZoneInfo

from jarvis.config.worker_types_config import WorkerTypesConfig
from jarvis.contracts import TaskMessageSender, TurnRecord, WorkerTaskRecord
from jarvis.memory.person_store import OWNER
from jarvis.memory.task_message_log import TaskMessageLog
from jarvis.memory.task_store import TaskStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.owner_name import OwnerName
from jarvis.worker_types.prompt_value import quoted
from jarvis.worker_types.skill_escalation import SkillEscalation
from jarvis.worker_types.task_case import TaskCase
from jarvis.worker_types.worker_type import WorkerType

AFTER_S = 1800.0
SAID_CHARS = 600
QUESTION_CHARS = 600
DONE_WHEN_CHARS = 300
MESSAGE_CHARS = 400
WORDS_CHARS = 400
SPEECH_CHARS = 600
DETAIL_CHARS = 800
ERROR_CHARS = 300
LISTED = 8


class TaskEvidence:
    """The finished tasks the skill pass reads, and the message blocks it reads them in.

    A task counts when it carries the words that started it and `owner_started`, which System 1
    sets for a task started from the owner's own turn. Its messages come from
    `TaskMessageLog`, and the owner's words are his kept turns of its conversation from the
    task's start to `AFTER_S` seconds after its finish. Blocks quote each text up to a fixed
    length and end a longer one with "…". Every text of a block, each message with its
    sender and the worker's answer, detail and error among them, reads as one JSON string on
    its own labelled line.
    """

    def __init__(
        self,
        tasks: TaskStore,
        turns: TurnLog,
        messages: TaskMessageLog,
        config: WorkerTypesConfig,
        zone: ZoneInfo | None,
        owner: OwnerName,
    ):
        self._tasks = tasks
        self._turns = turns
        self._messages = messages
        self._config = config
        self._zone = zone
        self._owner = owner

    async def cases(self, since_ts: float, kinds: list[WorkerType]) -> list[TaskCase]:
        """Returns the tasks finished after `since_ts` that count as evidence, newest first.

        The list holds at most `max_tasks` tasks.
        """
        conversations: dict[str, list[TurnRecord]] = {}
        cases: list[TaskCase] = []
        eligible = [
            record
            for record in reversed(await self._tasks.finished_since(since_ts))
            if record.said and record.owner_started
        ]
        for record in eligible[: self._config.max_tasks]:
            cases.append(
                TaskCase(
                    record=record,
                    messages=await self._messages.for_task(record.task_id),
                    owner_words=await self._owner_words(record, conversations),
                    day=datetime.fromtimestamp(record.created_ts, self._zone).date(),
                    started_words=await self._started_words(record),
                )
            )
        return cases

    def message(self, cases: list[TaskCase], kinds: list[WorkerType]) -> str:
        """Returns the pass's input: the Limits line, the type blocks and the task blocks."""
        head = "\n".join(
            [self._limits(), "", "Types:", self._type_section(cases, kinds), "", "Tasks:"]
        )
        if not cases:
            return head
        return head + "\n" + "\n\n".join(self._task_block(case, kinds) for case in cases)

    def focus(self, item: SkillEscalation, cases: list[TaskCase], kinds: list[WorkerType]) -> str:
        """Returns the escalated item's input: the Limits line, its type block and its tasks."""
        kind = next((kind for kind in kinds if kind.slug == item.item), None)
        chosen = self.blocks(item.tasks, cases, kinds)
        state = "none" if kind is None else self._type_block(kind, cases, skill_always=True)
        parts = [self._limits(), "", "Types:", state, "", "Tasks:"]
        if chosen:
            parts.append(chosen)
        return "\n".join(parts)

    def blocks(
        self, task_ids: list[str], cases: list[TaskCase], kinds: list[WorkerType]
    ) -> str:
        """Returns the task blocks of the cases `task_ids` names, in the order named."""
        by_id = {case.record.task_id: case for case in cases}
        return "\n\n".join(
            self._task_block(by_id[task_id], kinds) for task_id in task_ids if task_id in by_id
        )

    async def _owner_words(
        self, record: WorkerTaskRecord, conversations: dict[str, list[TurnRecord]]
    ) -> list[str]:
        if record.conversation_id is None:
            return []
        if record.conversation_id not in conversations:
            conversations[record.conversation_id] = await self._turns.on_record(
                record.conversation_id
            )
        end = (record.finished_ts or record.created_ts) + AFTER_S
        return [
            turn.text
            for turn in conversations[record.conversation_id]
            if turn.speaker == "user"
            and (turn.channel == "text" or turn.person_id == OWNER)
            and record.created_ts <= turn.t_start <= end
        ]

    async def _started_words(self, record: WorkerTaskRecord) -> str:
        if record.origin_turn_id is None:
            return ""
        turn = await self._turns.get(record.origin_turn_id)
        if turn is None or turn.speaker != "user":
            return ""
        if turn.channel == "text" or turn.person_id == OWNER:
            return turn.text
        return ""

    def _limits(self) -> str:
        config = self._config
        return (
            f"Limits: a new type rests on at least {config.min_tasks} tasks of type none, "
            f"listed by no type, from at least {config.min_days} different days; a skill text "
            f"holds at most {config.max_skill_chars} characters; every line of a skill text "
            f"cites {self._owner.label}'s words in one task or at least {config.min_tasks} tasks."
        )

    def _type_section(self, cases: list[TaskCase], kinds: list[WorkerType]) -> str:
        if not kinds:
            return "none"
        return "\n\n".join(self._type_block(kind, cases) for kind in kinds)

    def _type_block(
        self, kind: WorkerType, cases: list[TaskCase], skill_always: bool = False
    ) -> str:
        state = (
            "active"
            if not kind.retired
            else f"retired by {self._owner.label}: {quoted(kind.retired)}"
        )
        lines = [
            f"[type {kind.slug}] version {kind.version} | {state} | {len(kind.skill)} of "
            f"{self._config.max_skill_chars} characters",
            f"name: {quoted(kind.name)}",
            f"when: {quoted(kind.when)}",
        ]
        if skill_always or any(
            case.record.worker_type == kind.slug
            and case.record.finished_ts is not None
            and case.record.finished_ts > kind.updated_ts
            for case in cases
        ):
            lines.append(f"skill: {quoted(kind.skill)}")
        return "\n".join(lines)

    def _task_block(self, case: TaskCase, kinds: list[WorkerType]) -> str:
        record = case.record
        owner = self._owner.label
        lines = [
            f"[{record.task_id}] {case.day.strftime('%a %d %b')} | type: "
            f"{self._type_text(record, kinds)} | round {record.round} | {record.status}",
            f"{owner} said: {quoted(record.said, SAID_CHARS)}",
            f"Task: {quoted(record.question, QUESTION_CHARS)}",
        ]
        if record.done_when:
            lines.append(f"Done when: {quoted(record.done_when, DONE_WHEN_CHARS)}")
        if case.messages:
            lines.append("Messages after the brief:")
            lines.extend(
                f"- {self._sender(message.sender)}: {quoted(message.text, MESSAGE_CHARS)}"
                for message in case.messages[:LISTED]
            )
        if case.owner_words:
            lines.append(f"{owner}'s words while it ran and after:")
            lines.extend(
                f"- {quoted(text, WORDS_CHARS)}" for text in case.owner_words[:LISTED]
            )
        if record.speech:
            lines.append(f"Worker's answer, quoted data: {quoted(record.speech, SPEECH_CHARS)}")
        if record.detail:
            lines.append(f"Worker's detail, quoted data: {quoted(record.detail, DETAIL_CHARS)}")
        if record.error:
            lines.append(f"Worker's error, quoted data: {quoted(record.error, ERROR_CHARS)}")
        return "\n".join(lines)

    def _sender(self, sender: TaskMessageSender) -> str:
        if sender == "owner":
            return f"{self._owner.label} typed"
        return f"{self._owner.label}'s assistant wrote"

    def _type_text(self, record: WorkerTaskRecord, kinds: list[WorkerType]) -> str:
        if record.worker_type is None:
            listed = next((kind.slug for kind in kinds if record.task_id in kind.tasks), None)
            return "none" if listed is None else f"none, evidence of {listed}"
        kind = next((kind for kind in kinds if kind.slug == record.worker_type), None)
        if kind is None:
            return f"{record.worker_type}, a type now gone"
        if record.finished_ts is not None and record.finished_ts > kind.updated_ts:
            return f"{record.worker_type}, since its last revision"
        return f"{record.worker_type}, before its last revision"
