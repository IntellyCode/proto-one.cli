from jarvis.contracts.events.event import Event


class WorkerStep(Event):
    """One line about what a running task is doing now."""

    task_id: str
    core: str | None
    line: str
