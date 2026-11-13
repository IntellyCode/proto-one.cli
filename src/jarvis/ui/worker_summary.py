from jarvis.contracts import WorkerEvent


class WorkerSummary:
    """The readable account of one worker task, in sentences.

    `text` is what the task is doing while it runs and its result once it ends: the sentence
    Jarvis spoke for it, or the first paragraph of its detail. `question` is what the worker was
    asked and `facts` is one line of effort, model, source count and cost. `now` is the task's
    `WorkerDigest` sentence.
    """

    def __init__(self, event: WorkerEvent, now: str) -> None:
        self._event = event
        self._now = now

    def question(self) -> str:
        """Returns what the worker was asked, taken from the event's `status: question` line."""
        return self._event.summary.partition(": ")[2]

    def text(self) -> str:
        """Returns the task's sentences."""
        event = self._event
        match event.status:
            case "queued":
                return self._now or "Waiting for a free core."
            case "running":
                return self._now or "Starting up."
            case "failed":
                return f"Stopped with an error: {_flat(event.error or 'no reason recorded')}"
            case "cancelled":
                return "Cancelled."
        paragraph = (event.detail or "").strip().split("\n\n")[0]
        return _flat(event.speech or paragraph) or "Finished."

    def facts(self) -> str:
        """Returns the effort, model, source count and cost of the task on one line."""
        event = self._event
        parts = [f"{event.effort} effort"]
        if event.model:
            parts.append(event.model)
        if event.sources:
            parts.append(f"{len(event.sources)} source{'s' if len(event.sources) > 1 else ''}")
        if event.cost_usd is not None:
            parts.append(f"${event.cost_usd:.3f}")
        return " · ".join(parts)


def _flat(text: str) -> str:
    return " ".join(text.split())
