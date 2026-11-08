from jarvis.contracts import (
    Correction,
    Event,
    HeartbeatTicked,
    MaintenanceFinished,
    TurnRecorded,
    WorkerEvent,
)

PARTIAL_PREFIX = "  ... "


class TranscriptPrinter:
    """Formats bus events, spoken text and the live partial as terminal lines.

    Voice turns print with their speaker, each corrected span in the `corrected` class; text
    turns print as typed and as written by the text speech output. A finished worker task prints
    its detail and every source in full. The live partial is one line cut to the terminal width.
    """

    def format(self, event: Event) -> str | None:
        """Returns the lines of `event`, or None for an event that prints nothing."""
        match event:
            case TurnRecorded(record=record) if record.channel == "voice":
                speaker = "You" if record.speaker == "user" else "Jarvis"
                return f"{speaker}: {_plain(self.segments(record.text, record.corrections))}"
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

    def segments(self, text: str, corrections: list[Correction]) -> list[tuple[str, str]]:
        """Returns `text` as style and text fragments, each corrected span in `corrected`."""
        fragments: list[tuple[str, str]] = []
        at = 0
        for correction in sorted(corrections, key=lambda item: item.start):
            if correction.start > at:
                fragments.append(("", text[at : correction.start]))
            fragments.append(("class:corrected", text[correction.start : correction.end]))
            at = correction.end
        if at < len(text):
            fragments.append(("", text[at:]))
        return fragments or [("", text)]

    def partial_segments(
        self, segments: list[tuple[str, str]], width: int
    ) -> list[tuple[str, str]]:
        """Returns `segments` as the live partial line, at most `width` characters long.

        Text longer than the line keeps its end behind a leading `…`.
        """
        room = width - len(PARTIAL_PREFIX)
        if _length(segments) > room:
            segments = [("", "…"), *_tail(segments, room - 1)]
        return [("", PARTIAL_PREFIX), *segments]


def _plain(segments: list[tuple[str, str]]) -> str:
    return "".join(text for _, text in segments)


def _length(segments: list[tuple[str, str]]) -> int:
    return sum(len(text) for _, text in segments)


def _tail(segments: list[tuple[str, str]], length: int) -> list[tuple[str, str]]:
    kept: list[tuple[str, str]] = []
    for style, text in reversed(segments):
        if length <= 0:
            break
        piece = text[-length:]
        kept.append((style, piece))
        length -= len(piece)
    return kept[::-1]


def _worker(event: WorkerEvent) -> str:
    cost = f" (${event.cost_usd:.3f})" if event.cost_usd is not None else ""
    lines = [f"[task] {event.summary}{cost}"]
    if event.status == "failed":
        lines.append(f"  error: {event.error}")
    if event.status == "done":
        lines.append(event.detail or "")
        lines.extend(f"  source: {source}" for source in event.sources)
    return "\n".join(lines)
