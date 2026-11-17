from collections.abc import Callable

from jarvis.contracts import (
    SignalLine,
    TaskPort,
    WorkerEvent,
    WorkerNotice,
    WorkerTaskRecord,
)
from jarvis.contracts.literals import TERMINAL_STATUSES as ENDED
from jarvis.reflection.room_log import RoomLog
from jarvis.signals.signal_renderer import SignalRenderer

RENDERER = SignalRenderer()
STARTERS = {"reflection": "you", "quick": "the quick self"}


class TaskRouting:
    """Sends the results of System 2's tasks and of the System 1 tasks it subscribed to into a pass.

    `consume` takes a `WorkerEvent`; a round of a task System 2 started or subscribed to enters
    the room log as one `[Task]` line with its full result, and `consume` returns True. A waiting
    round keeps its subscription, so its later rounds enter too; an ended task drops it. A quiet
    event enters nothing and returns False. `notice`
    takes a `WorkerNotice`; a quiet or question notice enters the room log and returns True, and
    an owner-message notice enters and returns False. `subscribe` adds a task to the subscribed
    ones. `tally` renders the `[Tasks]`
    lines of the queued and running tasks, a snapshot of the moment with the latest step of each
    running task when `last_step` is given, and `listing` one
    line per task of the run. `clear` drops the subscriptions; `subscribed` lists them and
    `restore` sets them.
    """

    def __init__(
        self,
        tasks: TaskPort,
        log: RoomLog,
        last_step: Callable[[str], tuple[float, str] | None] | None = None,
    ):
        self._tasks = tasks
        self._log = log
        self._last_step = last_step
        self._subscribed: set[str] = set()

    @property
    def subscribed(self) -> list[str]:
        """Returns the ids of the subscribed tasks."""
        return sorted(self._subscribed)

    def subscribe(self, task_id: str):
        """Makes the result of task `task_id` start a pass."""
        self._subscribed.add(task_id)

    def restore(self, task_ids: list[str]):
        """Sets the subscriptions to `task_ids`."""
        self._subscribed = set(task_ids)

    def clear(self):
        """Drops every subscription."""
        self._subscribed.clear()

    def consume(self, event: WorkerEvent) -> bool:
        """Logs the result of a round of System 2 and returns whether a pass should start.

        A waiting round keeps its subscription and an ended task drops it. A quiet event returns
        False. The end of a round the owner started is logged and starts none.
        """
        if event.quiet or (event.status != "waiting" and event.status not in ENDED):
            return False
        if event.started_by != "reflection" and event.task_id not in self._subscribed:
            return False
        if event.status != "waiting":
            self._subscribed.discard(event.task_id)
        head = (
            f"{event.task_id} {event.status} "
            f"(effort {event.effort}, model {event.model or 'default'}): "
        )
        parts = [head + event.summary, event.speech, event.detail, event.error]
        if event.sources:
            parts.append("Sources: " + ", ".join(event.sources))
        if event.evidence_note:
            parts.append(event.evidence_note)
        if event.evidence_misses:
            parts.append("Quotes the files lack:\n" + "\n".join(event.evidence_misses))
        text = "\n".join(part for part in parts if part)
        self._log.append([RENDERER.render([SignalLine(tag="Task", label=None, text=text)])])
        return not event.by_owner

    def notice(self, event: WorkerNotice) -> bool:
        """Logs a worker notice and returns whether a pass should start.

        A question raised in a round the owner started stays in the worker view.
        """
        match event.kind:
            case "quiet":
                self._log.append([_line("Task", event.text)])
                return True
            case "question":
                if event.by_owner:
                    return False
                text = f"{event.task_id} ({event.core}) asks: {event.text}"
                self._log.append([_line("Worker question", text)])
                return True
            case "owner_message":
                self._log.append([_line("Task", event.text)])
                return False

    def conversation(self, task_id: str) -> str:
        """Returns the conversation the task serves, or an empty id."""
        record = next((item for item in self._tasks.all() if item.task_id == task_id), None)
        return "" if record is None or record.conversation_id is None else record.conversation_id

    def tally(self, now: float) -> list[str]:
        """Returns the `[Tasks]` lines of the queued and running tasks."""
        records = self._tasks.running()
        if not records:
            return [_render("none queued or running")]
        return [_render(self._line(record, now)) for record in records]

    def listing(self, now: float) -> str:
        """Returns one line for every task of the run, newest last."""
        records = self._tasks.all()
        if not records:
            return "No tasks have been started."
        return "\n".join(self._line(record, now) for record in records)

    def _line(self, record: WorkerTaskRecord, now: float) -> str:
        if record.status == "running":
            status = f"running for {_age(now - (record.started_ts or record.created_ts))}"
        elif record.status == "queued":
            status = f"queued for {_age(now - record.created_ts)}"
        else:
            status = record.status
        line = (
            f"{record.task_id} | {record.question} | "
            f"effort {record.effort}, model {record.model or 'default'} | "
            f"{status} | started by {STARTERS[record.started_by]}"
        )
        if record.started_by == "quick":
            line += " | subscribed" if record.task_id in self._subscribed else " | unsubscribed"
        if record.status == "running" and self._last_step is not None:
            step = self._last_step(record.task_id)
            if step is not None:
                line += f" | last step {_age(now - step[0])} ago: {step[1]}"
        return line


def _render(text: str) -> str:
    return RENDERER.render([SignalLine(tag="Tasks", label=None, text=text)])


def _line(tag: str, text: str) -> str:
    return RENDERER.render([SignalLine(tag=tag, label=None, text=text)])


def _age(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"
