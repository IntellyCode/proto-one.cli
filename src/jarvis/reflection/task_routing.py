from jarvis.contracts import SignalLine, TaskPort, WorkerEvent, WorkerTaskRecord
from jarvis.reflection.room_log import RoomLog
from jarvis.signals.signal_renderer import SignalRenderer

RENDERER = SignalRenderer()
ENDED = ("done", "failed", "cancelled")
STARTERS = {"reflection": "you", "quick": "the quick self"}


class TaskRouting:
    """Sends the results of System 2's tasks and of the System 1 tasks it subscribed to into a pass.

    `consume` takes a `WorkerEvent`; an ended task that System 2 started or subscribed to enters
    the room log as one `[Task]` line with its full result, and `consume` returns True. `subscribe`
    adds a task to the subscribed ones. `tally` renders the `[Tasks]` lines of the queued and
    running tasks, a snapshot of the moment, and `listing` one line per task of the run. `clear`
    drops the subscriptions; `subscribed` lists them and `restore` sets them.
    """

    def __init__(self, tasks: TaskPort, log: RoomLog):
        self._tasks = tasks
        self._log = log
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
        """Logs the result of an ended task of System 2 and returns whether a pass should start."""
        if event.status not in ENDED:
            return False
        if event.started_by != "reflection" and event.task_id not in self._subscribed:
            return False
        self._subscribed.discard(event.task_id)
        head = f"{event.task_id} {event.status} ({event.kind}, effort {event.effort}): "
        parts = [head + event.summary, event.speech, event.detail, event.error]
        if event.sources:
            parts.append("Sources: " + ", ".join(event.sources))
        text = "\n".join(part for part in parts if part)
        self._log.append([RENDERER.render([SignalLine(tag="Task", label=None, text=text)])])
        return True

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
            f"{record.task_id} | {record.question} | {record.kind}, effort {record.effort} | "
            f"{status} | started by {STARTERS[record.started_by]}"
        )
        if record.started_by == "quick":
            line += " | subscribed" if record.task_id in self._subscribed else " | unsubscribed"
        return line


def _render(text: str) -> str:
    return RENDERER.render([SignalLine(tag="Tasks", label=None, text=text)])


def _age(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"
