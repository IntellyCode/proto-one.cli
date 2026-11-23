import math

from jarvis.contracts import (
    Correction,
    Event,
    HeartbeatTicked,
    MaintenanceFinished,
    SpeakerCorrected,
    SpeakerLabel,
    SpeakerLabelled,
    TurnRecord,
    TurnRecorded,
    WorkerEvent,
)

PARTIAL_PREFIX = "  ... "
USER_LABEL = "You"
UNKNOWN_LABEL = "Unknown"
ASSISTANT_LABEL = "Jarvis"
ROWS = 3
SENTENCE_MARKS = ".?!"


class TranscriptPrinter:
    """Formats bus events, spoken text and the live partial as terminal lines.

    A `SpeakerLabelled` event adds a labelled span to its utterance, replacing the span of the
    same segment id; a voice turn prints under the display name of the label whose span overlaps
    the turn most. A turn that no label overlaps, and a turn without a person or labels, prints
    under `Unknown`; a turn with a person and no labels prints under the display its person last
    showed, else `Unknown`. `live_label` names the speaker of an utterance still being heard by
    its latest label, else `Unknown`. Jarvis's turns print under `Jarvis`, each corrected span in
    the `corrected` class. A `SpeakerCorrected` event sets the name its turns print under from
    then on. Typed turns print under `You`, as typed, and Jarvis's as written by the text speech
    output. A worker task that ends a round prints its detail and every source in full; a quiet
    event prints its head line alone. `revealed` returns the words of Jarvis's reply spoken so
    far. `live_segments` drops the sentence mark that ends the live partial. `partial_segments`
    cuts the live partial to one line of the terminal width and `partial_rows` wraps it over the
    latest rows.
    """

    def __init__(self):
        self._labels: dict[str, list[SpeakerLabel]] = {}
        self._corrected: dict[str, str] = {}
        self._shown: dict[str, str] = {}

    def format(self, event: Event) -> str | None:
        """Returns the lines of `event`, or None for an event that prints nothing."""
        match event:
            case SpeakerCorrected(turn_ids=turn_ids, display=display):
                self._corrected.update(dict.fromkeys(turn_ids, display))
            case SpeakerLabelled(utterance_id=utterance_id, label=label):
                held = self._labels.setdefault(utterance_id, [])
                held[:] = [old for old in held if old.segment_id != label.segment_id] + [label]
                if label.person_id is not None:
                    self._shown[label.person_id] = label.display
            case TurnRecorded(record=record) if record.channel == "voice":
                text = _plain(self.segments(record.text, record.corrections))
                return f"{self.speaker(record)}: {text}"
            case WorkerEvent():
                return _worker(event)
            case HeartbeatTicked(record=record):
                return f"[heartbeat] {record.outcome} {record.page}: {record.summary or ''}"
            case MaintenanceFinished():
                return f"[{event.role}] {event.summary}"
        return None

    def speaker(self, record: TurnRecord) -> str:
        """Returns the label of the speaker of `record`."""
        if record.speaker != "user":
            return ASSISTANT_LABEL
        if record.channel != "voice":
            return USER_LABEL
        if record.turn_id in self._corrected:
            return self._corrected[record.turn_id]
        labels = self._labels.get(record.utterance_id or "")
        if labels:
            best = max(labels, key=lambda label: _overlap(label, record))
            return best.display if _overlap(best, record) > 0 else UNKNOWN_LABEL
        if record.person_id is None:
            return UNKNOWN_LABEL
        return self._shown.get(record.person_id, UNKNOWN_LABEL)

    def live_label(self, utterance_id: str | None) -> str:
        """Returns the display of the latest label of `utterance_id`, else `Unknown`."""
        labels = self._labels.get(utterance_id or "")
        return labels[-1].display if labels else UNKNOWN_LABEL

    def spoken(self, text: str) -> str:
        """Returns the line of one clause of Jarvis's speech."""
        return f"{ASSISTANT_LABEL}: {text}"

    def revealed(self, reply: list[tuple[str, float, float | None]], now: float) -> str:
        """Returns the words of `reply` spoken by `now`.

        Each clause is a text, the time its playback started and its seconds when known. A clause
        with known seconds shows its words in proportion to the time elapsed; a clause without
        shows whole from its start.
        """
        shown: list[str] = []
        for text, started, seconds in reply:
            words = text.split()
            if seconds:
                words = words[: math.ceil(len(words) * min(1.0, (now - started) / seconds))]
            shown.extend(words)
        return " ".join(shown)

    def partial_rows(
        self, segments: list[tuple[str, str]], width: int, rows: int = ROWS
    ) -> list[list[tuple[str, str]]]:
        """Returns `segments` wrapped at `width` characters, the latest `rows` rows.

        A width below 1 wraps at 1 character. Rows break at spaces; a word longer than `width`
        breaks at `width`. Each row keeps the style of every character.
        """
        width = max(width, 1)
        lines: list[list[tuple[str, str]]] = [[]]
        for word in _words(segments):
            body = _body(word)
            if lines[-1] and len(lines[-1]) + body > width:
                lines.append([])
            while body > width:
                lines[-1].extend(word[:width])
                lines.append([])
                word, body = word[width:], body - width
            lines[-1].extend(word)
        return [_group(line) for line in lines[-rows:]]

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

    def live_segments(self, text: str, corrections: list[Correction]) -> list[tuple[str, str]]:
        """Returns the live partial `text` as segments without the sentence mark that ends it.

        A `.`, `?` or `!` shows once a word follows it; corrections clip to the shown text.
        """
        shown = text.rstrip(SENTENCE_MARKS)
        clipped = [
            correction.model_copy(update={"end": min(correction.end, len(shown))})
            for correction in corrections
            if correction.start < len(shown)
        ]
        return self.segments(shown, clipped)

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


def _overlap(label: SpeakerLabel, record: TurnRecord) -> float:
    return min(label.end_ts, record.t_end) - max(label.start_ts, record.t_start)


def _words(segments: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    words: list[list[tuple[str, str]]] = []
    previous = " "
    for style, text in segments:
        for char in text:
            if char != " " and previous == " ":
                words.append([])
            if not words:
                words.append([])
            words[-1].append((style, char))
            previous = char
    return words


def _body(word: list[tuple[str, str]]) -> int:
    return len("".join(char for _, char in word).rstrip())


def _group(line: list[tuple[str, str]]) -> list[tuple[str, str]]:
    grouped: list[tuple[str, str]] = []
    for style, char in line[: _body(line)]:
        if grouped and grouped[-1][0] == style:
            grouped[-1] = (style, grouped[-1][1] + char)
        else:
            grouped.append((style, char))
    return grouped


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
    lines = [f"[task] {event.core} {event.summary}"]
    if event.quiet:
        return lines[0]
    if event.status == "failed":
        lines.append(f"  error: {event.error}")
    if event.status in ("done", "waiting"):
        lines.append(event.detail or "")
        lines.extend(f"  source: {source}" for source in event.sources)
    return "\n".join(lines)
