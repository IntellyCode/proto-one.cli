import time

from jarvis.app import jarvis_app
from jarvis.bus import EventBus
from jarvis.contracts import (
    Event,
    ExchangeRecorded,
    FinalTranscript,
    PlaybackChanged,
    SpeakerLabelled,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    ThoughtPassed,
    ThoughtResolved,
    TurnRecorded,
    TurnStateChanged,
)

RECORDED = (
    ExchangeRecorded,
    FinalTranscript,
    PlaybackChanged,
    SpeakerLabelled,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    ThoughtPassed,
    ThoughtResolved,
    TurnRecorded,
    TurnStateChanged,
)


class TimelineRecorder:
    """Records the speaking path of a running `JarvisApp` as `(ts, kind, detail)` rows.

    `install()` swaps `jarvis_app.EventBus` for a bus that notes every speech edge, turn state
    change, final transcript, speaker label, playback edge, recorded turn, generation end
    (`ExchangeRecorded`) and thought passed or resolved by System 2. `restore()` puts the
    original bus back. `last_ts` is the time of the latest row and `last_commit_ts` the time of
    the latest user turn.
    """

    def __init__(self) -> None:
        self.rows: list[tuple[float, str, str]] = []
        self.last_ts = time.time()
        self.last_commit_ts = 0.0
        self._original_bus: type[EventBus] | None = None

    def note(self, kind: str, detail: str, ts: float | None = None) -> None:
        """Appends one row stamped `ts`, or with the current time."""
        stamp = time.time() if ts is None else ts
        self.rows.append((stamp, kind, detail))
        self.last_ts = stamp

    def install(self) -> None:
        """Wraps the event bus."""
        recorder = self
        self._original_bus = jarvis_app.EventBus

        class RecordingBus(EventBus):
            def publish(self, event: Event) -> None:
                if isinstance(event, RECORDED):
                    recorder.record(event)
                super().publish(event)

        jarvis_app.EventBus = RecordingBus

    def restore(self) -> None:
        """Puts the original bus back."""
        jarvis_app.EventBus = self._original_bus

    def record(self, event: Event) -> None:
        """Appends the row of one bus event."""
        match event:
            case SpeechStarted():
                self.note("speech_started", f"onset {event.onset_ts:.2f}", event.ts)
            case SpeechStopped():
                self.note("pause_onset", f"offset {event.offset_ts:.2f}", event.ts)
            case SpeechSegment():
                seconds = len(event.samples) / 16_000
                self.note("segment", f"{event.segment_id} {seconds:.2f} s", event.ts)
            case TurnStateChanged():
                self.note("state", f"{event.old} -> {event.new}", event.ts)
            case FinalTranscript():
                self.note("final", repr(event.text), event.ts)
            case SpeakerLabelled():
                label = event.label
                detail = f"{label.segment_id} {label.display} band={label.band} score={label.score}"
                self.note("speaker_labelled", detail, event.ts)
            case PlaybackChanged():
                self.note("playback", "playing" if event.playing else "idle", event.ts)
            case ExchangeRecorded():
                self.note("generation_end", f"{event.turn_id} {len(event.lines)} lines", event.ts)
            case ThoughtPassed():
                thought = event.thought
                self.note("thought_passed", f"{thought.thought_id} {thought.level}", event.ts)
            case ThoughtResolved():
                self.note("thought_resolved", f"{event.thought_id} {event.fate}", event.ts)
            case TurnRecorded():
                record = event.record
                if record.speaker == "user":
                    self.last_commit_ts = event.ts
                self.note("turn_recorded", f"{record.speaker}: {record.text!r}", event.ts)
