from jarvis.contracts.events.event import Event


class WorkerViewChanged(Event):
    """The task whose own log the worker view shows; None for every other view or sub-agent log."""

    task_id: str | None
