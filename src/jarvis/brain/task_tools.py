import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Literal

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.task_admission import TaskAdmission
from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_schema import (
    ANSWER_TASK_SCHEMA,
    MESSAGE_TASK_SCHEMA,
    RELAUNCH_TASK_SCHEMA,
    TASK_ID_SCHEMA,
    start_task_schema,
)
from jarvis.contracts import TaskMessageSender, TaskPort, TaskRequest
from jarvis.ids import new_id
from jarvis.sdk.tool_reply import READ_ONLY, text

if TYPE_CHECKING:
    from jarvis.skills.skills import Skills


OUTSIDE = "That task is outside the tasks I can see."


class TaskTools:
    """The task tools both selves serve.

    `start_task`, `task_result`, `message_task`, `cancel_task` and `relaunch_task` serve both
    selves; System 1 also answers a task's question with `answer_task`. System 1 lists the tasks
    it started (`quick`) and System 2 lists every task; `message_task`, `cancel_task` and
    `relaunch_task` act on the tasks the serving self lists and answer any other task id with
    one line.

    `origin` returns where a request comes from. A `cwd` and `writes` pass `TaskAdmission`; a
    request with `writes`, and a message or relaunch to a task that writes, needs the requester's
    turn to be the owner's (`OwnerTurn`). `started_by` names the self that serves these tools and
    selects the lines it reads. A relaunch with `writes` widens a task's write folders when the
    task is `owner_started`, the requester's turn is the owner's own, and the folders pass
    `TaskAdmission`.
    With `screen` set on the tools, `start_task` offers a `screen` argument that marks a task
    that works at the owner's screen; it takes effect for System 1's tasks started from the
    owner's own turn. System 1's `start_task` offers a `persistent` argument for work that stays
    with the owner: the task keeps its session and waits for his next words after each answer,
    and a task with `screen` is always persistent. One screen task lives at a time: a screen start
    while one lives goes to it as a message carrying the owner's words and the request. A task
    with `screen` takes `message_task`,
    `relaunch_task` and
    `answer_task` from System 1 on the owner's own turn; System 2 and a guest's turn receive a
    refusal line. With `skills`, both selves' `start_task` takes `skills`, the names `Skills.admit`
    resolves to learned and owner skills.
    """

    def __init__(
        self,
        tasks: TaskPort,
        admission: TaskAdmission,
        owner: OwnerTurn,
        origin: Callable[[], Awaitable[TaskOrigin]],
        started_by: Literal["quick", "reflection"],
        owner_label: str,
        clock: Callable[[], float] = time.time,
        screen: bool = False,
        skills: "Skills | None" = None,
    ):
        self._tasks = tasks
        self._admission = admission
        self._owner = owner
        self._origin = origin
        self._started_by = started_by
        self._sender: TaskMessageSender | None = "quick" if started_by == "quick" else None
        self._owner_label = owner_label
        self._clock = clock
        self._screen = screen
        self._skills = skills

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns the task tools, in the order they are served."""
        start = (
            "Starts a piece of your own work that runs while you keep talking: reading and "
            f"research, code, documents, and every action in {self._owner_label}'s apps and "
            "Chrome beyond your quick tools. Choose its model and effort by the work's "
            "stakes and difficulty. Its result comes back to you."
            if self._started_by == "quick"
            else "Starts a background task of your own; its result starts your next pass. `said` "
            "holds the words of the person the task serves."
        )
        start_schema = start_task_schema(self._started_by == "quick", self._skills is not None)
        if not self._screen:
            start_schema = {
                **start_schema,
                "properties": {
                    name: value
                    for name, value in start_schema["properties"].items()
                    if name != "screen"
                },
            }
        tools = [
            tool("start_task", start, start_schema)(self._start_task),
            tool(
                "task_result",
                "Returns the status and full result of a task, from this run or an earlier one. "
                "A result held until the person asks is delivered by reading it here.",
                TASK_ID_SCHEMA,
                READ_ONLY,
            )(self._task_result),
            tool(
                "message_task",
                "Sends a message to one of your tasks, running or finished: a correction, a new "
                "detail or a follow-up. A running task reads it at its next step; a finished one "
                "reopens with all it did. Its reply comes back like a result.",
                MESSAGE_TASK_SCHEMA,
            )(self._message_task),
            tool(
                "cancel_task",
                "Cancels a queued or running task, or drops a held result the person let go.",
                TASK_ID_SCHEMA,
            )(self._cancel_task),
            tool(
                "relaunch_task",
                "Starts a task again at a new effort or model, when it proves harder or easier "
                "than you judged, or with write access to the folders in `writes` when "
                f"{self._owner_label}'s own words for the task meant changing files there. It "
                "keeps its brief and its work so far; `note` tells it what changed.",
                RELAUNCH_TASK_SCHEMA,
            )(self._relaunch_task),
        ]
        if self._started_by == "quick":
            tools.append(
                tool(
                    "answer_task",
                    "Answers the question one of your tasks put to you; the task continues with "
                    "your answer. An answer to a task that writes files comes from "
                    f"{self._owner_label}'s own words.",
                    ANSWER_TASK_SCHEMA,
                )(self._answer_task)
            )
        return tools

    async def _start_task(self, args: dict[str, Any]) -> dict[str, Any]:
        origin = await self._origin()
        try:
            refusal = await self._owner.refusal(origin.requester_turn_id)
            owner_turn = refusal is None
            cwd, writes, line = self._admission.admit(
                args.get("cwd"),
                args.get("writes") or [],
                owner_turn,
            )
        except ValueError as refusal:
            return text(str(refusal))
        skills, skills_line = [], None
        if self._skills is not None and args.get("skills"):
            skills, skills_line = self._skills.admit(args["skills"])
        screen = (
            self._screen
            and bool(args.get("screen"))
            and self._started_by == "quick"
            and owner_turn
        )
        persistent = (
            self._started_by == "quick"
            and owner_turn
            and (bool(args.get("persistent")) or screen)
        )
        living = next((task for task in self._tasks.companions() if task.screen), None)
        if screen and living is not None:
            message = f'{self._owner_label} said: "{args["said"]}" {args["question"]}'
            line = await self._tasks.message(living.task_id, message, sender=self._sender)
            return text(f"The screen work {living.task_id} takes it: {line}")
        request = TaskRequest(
            task_id=new_id("K"),
            conversation_id=origin.conversation_id,
            origin_turn_id=origin.origin_turn_id,
            question=args["question"],
            effort=args["effort"],
            created_ts=self._clock(),
            started_by=self._started_by,
            said=args["said"],
            done_when=args["done_when"],
            cwd=cwd,
            writes=writes,
            deliver=args.get("deliver", "now"),
            model=args["model"],
            owner_started=self._started_by == "quick" and owner_turn,
            screen=screen,
            persistent=persistent,
            skills=skills,
        )
        record = await self._tasks.submit(request)
        if record.status == "failed":
            return text(f"Task {record.task_id} stopped before it started: {record.error}.")
        if self._started_by == "quick" and refusal is not None:
            logger.info("Task {} starts without the owner's tools: {}", record.task_id, refusal)
        if self._started_by == "quick":
            started = (
                f"Started ({record.task_id}) on {record.model}; its result comes back to you. "
                "You already said so; the reply ends here unless more was asked."
            )
        else:
            started = (
                f"Task {record.task_id} is {record.status}; "
                "its full result starts your next pass."
            )
        return text(" ".join(part for part in (started, line, skills_line) if part))

    async def _task_result(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args["task_id"]
        record = await self._tasks.get(task_id)
        if record is None:
            return text(f"Task {task_id} is unknown.")
        if not self._lists(record):
            return text(OUTSIDE)
        if record.held and self._started_by == "quick":
            await self._tasks.release(task_id)
        if record.status in ("queued", "running"):
            return text(f"Task {record.task_id} is {record.status}.")
        parts = [f"Task {record.task_id} {record.status}: {record.question}"]
        if record.evidence_note:
            parts.append(record.evidence_note)
        parts += [part for part in (record.speech, record.detail, record.error) if part]
        if record.sources:
            parts.append("Sources: " + ", ".join(record.sources))
        return text("\n".join(parts))

    async def _message_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args["task_id"]
        record = await self._tasks.get(task_id)
        if record is None:
            return text(f"Task {task_id} is unknown.")
        if not self._lists(record):
            return text(OUTSIDE)
        if record.screen and self._started_by != "quick":
            return text(self._screen_refusal(task_id))
        if (record.screen or record.writes) and not await self._owner_holds():
            return text(self._owner_refusal(task_id))
        sent = await self._tasks.message(task_id, args["text"], sender=self._sender)
        if self._started_by == "quick" and not record.owner_started:
            sent += (
                f" Task {task_id} runs without {self._owner_label}'s tools; a new task started "
                f"from {self._owner_label}'s current turn carries them."
            )
        return text(sent)

    async def _cancel_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args["task_id"]
        record = await self._tasks.get(task_id)
        if record is not None and not self._lists(record):
            return text(OUTSIDE)
        if await self._tasks.cancel(task_id):
            return text(f"Task {task_id} is cancelled.")
        return text(f"Task {task_id} has ended.")

    async def _relaunch_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args["task_id"]
        record = await self._tasks.get(task_id)
        if record is None:
            return text(f"Task {task_id} is unknown.")
        if not self._lists(record):
            return text(OUTSIDE)
        return text(await self._relaunch(record, args, await self._owner_holds()))

    async def relaunch_for_owner(self, task_id: str, note: str | None = None) -> str:
        """Relaunches the task on the owner's own request and returns the line he reads.

        The request passes the same admission as `relaunch_task` with the owner's authority.
        """
        record = await self._tasks.get(task_id)
        if record is None:
            return f"Task {task_id} is unknown."
        return await self._relaunch(record, {"task_id": task_id, "note": note}, True)

    async def _relaunch(self, record: Any, args: dict[str, Any], owner: bool) -> str:
        """Admits and runs the relaunch of `record`; `owner` tells whether the owner asked."""
        task_id = record.task_id
        if record.screen and self._started_by != "quick":
            return self._screen_refusal(task_id)
        if (record.screen or record.writes) and not owner:
            return self._owner_refusal(task_id)
        requested = args.get("writes") or []
        if not requested:
            return await self._tasks.relaunch(
                task_id,
                args.get("effort"),
                args.get("model"),
                args.get("note"),
                sender=self._sender,
            )
        if not record.owner_started or not owner:
            return (
                f"Task {task_id} was started by someone other than {self._owner_label}, so it "
                "stays read-only."
            )
        try:
            _, writes, line = self._admission.admit(
                record.cwd, sorted({*record.writes, *requested}), True
            )
        except ValueError as refusal:
            return str(refusal)
        if line is not None:
            return line
        return await self._tasks.relaunch(
            task_id,
            args.get("effort"),
            args.get("model"),
            args.get("note"),
            writes,
            sender=self._sender,
        )

    async def _answer_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args["task_id"]
        record = await self._tasks.get(task_id)
        if record is None:
            return text(f"Task {task_id} is unknown.")
        if not self._lists(record):
            return text(OUTSIDE)
        if (record.screen or record.writes) and not await self._owner_holds():
            return text(self._owner_refusal(task_id))
        if await self._tasks.answer(task_id, args["answer"], sender=self._sender):
            return text(f"Answered; {task_id} continues.")
        return text(f"{task_id} is asking nothing at the moment.")

    def _lists(self, record: Any) -> bool:
        """Returns whether the serving self lists the task; System 1 lists its own, System 2 all."""
        return self._started_by == "reflection" or record.started_by == "quick"

    async def _owner_holds(self) -> bool:
        origin = await self._origin()
        return await self._owner.holds(origin.requester_turn_id)

    def _owner_refusal(self, task_id: str) -> str:
        return f"Task {task_id} acts on {self._owner_label}'s own words; ask him."

    def _screen_refusal(self, task_id: str) -> str:
        return (
            f"Task {task_id} works at {self._owner_label}'s screen and takes its follow-ups from "
            f"the quick self, who relays {self._owner_label}'s words; pass your idea to the quick "
            "self as a thought."
        )
