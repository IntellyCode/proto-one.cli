from jarvis.contracts import (
    Event,
    HeartbeatTicked,
    MaintenanceFinished,
    TurnRecorded,
    WorkerEvent,
)

PARTIAL_PREFIX = "  ... "


class TranscriptPrinter:
    """Formats bus events, spoken text and the live partial as terminal lines.

    Voice turns print with their speaker; text turns print as typed and as written by the text
    speech output. A finished worker task prints its detail and every source in full. The live
    partial is one line cut to the terminal width.
    """

    def format(self, event: Event) -> str | None:
        """Returns the lines of `event`, or None for an event that prints nothing."""
        match event:
            case TurnRecorded(record=record) if record.channel == "voice":
                speaker = "You" if record.speaker == "user" else "Jarvis"
                return f"{speaker}: {record.text}"
            case WorkerEvent():
                return _worker(event)
            case HeartbeatTicked(record=record):
                return f"[heartbeat] {record.outcome} {record.page}: {record.summary or ''}"
            case MaintenanceFinished():
                return f"[{event.role}] {event.summary}"
        return None

    def spoken(self, text: str) -> str:
        """Returns the line of one clause of Jarvis's speech."""
        return f"Jarvis: {text}"

    def partial(self, text: str, width: int) -> str:
        """Returns the live partial line of `text`, at most `width` characters long.

        Text longer than the line keeps its end behind a leading `…`.
        """
        room = width - len(PARTIAL_PREFIX)
        if len(text) > room:
            text = "…" + text[len(text) - room + 1 :]
        return PARTIAL_PREFIX + text


def _worker(event: WorkerEvent) -> str:
    cost = f" (${event.cost_usd:.3f})" if event.cost_usd is not None else ""
    lines = [f"[task] {event.summary}{cost}"]
    if event.status == "failed":
        lines.append(f"  error: {event.error}")
    if event.status == "done":
        lines.append(event.detail or "")
        lines.extend(f"  source: {source}" for source in event.sources)
    return "\n".join(lines)
