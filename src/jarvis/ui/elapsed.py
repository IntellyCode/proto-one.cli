from jarvis.contracts import WorkerEvent


def clock(seconds: float) -> str:
    """Returns `seconds` as `42s`, `3m05s` or `1h02m`."""
    total = max(int(seconds), 0)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m{total % 60:02d}s"
    return f"{total // 3600}h{total % 3600 // 60:02d}m"


def run_time(event: WorkerEvent, now: float) -> str | None:
    """Returns the time the task has run as `now` reads it, or its total once it has ended.

    A running task counts up to `now`; any other status counts to the task's end, or to the
    event when the task has none. A queued task, or one that has not started, returns `None`.
    """
    if event.started_ts is None or event.status == "queued":
        return None
    end = now if event.status == "running" else event.finished_ts or event.ts
    return clock(end - event.started_ts)
