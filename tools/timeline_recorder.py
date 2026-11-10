import time

from jarvis.app import jarvis_app
from jarvis.bus import EventBus
from jarvis.contracts import (
    Event,
    FinalTranscript,
    Heard,
    PlaybackChanged,
    SpeakerLabelled,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    TurnRecorded,
    TurnStateChanged,
)
from jarvis.voice.line_drafter import LineDrafter, words

RECORDED = (
    FinalTranscript,
    PlaybackChanged,
    SpeakerLabelled,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    TurnRecorded,
    TurnStateChanged,
)


class TimelineRecorder:
    """Records the voice path of a running `JarvisApp` as `(ts, kind, detail)` rows.

    `install()` swaps `jarvis_app.EventBus` for a bus that notes every speech edge, turn state
    change, final transcript, speaker label, playback edge and recorded turn, and wraps the
    line drafter's `draft`, `discard` and `take` to note each call and what `take` returned.
    `restore()` puts the originals back. `last_ts` is the time of the latest row and
    `last_commit_ts` the time of the latest user turn.
    """

    def __init__(self):
        self.rows: list[tuple[float, str, str]] = []
        self.last_ts = time.time()
        self.last_commit_ts = 0.0
        self._originals: tuple = ()

    def note(self, kind: str, detail: str, ts: float | None = None):
        """Appends one row stamped `ts`, or with the current time."""
        stamp = time.time() if ts is None else ts
        self.rows.append((stamp, kind, detail))
        self.last_ts = stamp

    def install(self):
        """Wraps the event bus and the line drafter."""
        recorder = self
        original_bus = jarvis_app.EventBus
        draft, discard, take = LineDrafter.draft, LineDrafter.discard, LineDrafter.take

        class RecordingBus(EventBus):
            def publish(self, event: Event):
                if isinstance(event, RECORDED):
                    recorder.record(event)
                super().publish(event)

        def noted_draft(drafter: LineDrafter, heard: Heard, said: list[str]):
            recorder.note("draft_start", repr(words(heard)))
            draft(drafter, heard, said)

        def noted_discard(drafter: LineDrafter):
            if drafter._draft is not None:
                recorder.note("draft_discard", repr(drafter._source))
            discard(drafter)

        async def noted_take(drafter: LineDrafter, heard: Heard):
            source = drafter._source
            reply = await take(drafter, heard)
            recorder.note("draft_played" if reply is not None else "draft_dropped", repr(source))
            return reply

        jarvis_app.EventBus = RecordingBus
        LineDrafter.draft, LineDrafter.discard, LineDrafter.take = (
            noted_draft,
            noted_discard,
            noted_take,
        )
        self._originals = (original_bus, draft, discard, take)

    def restore(self):
        """Puts the original bus and drafter methods back."""
        jarvis_app.EventBus, LineDrafter.draft, LineDrafter.discard, LineDrafter.take = (
            self._originals
        )

    def record(self, event: Event):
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
            case TurnRecorded():
                record = event.record
                if record.speaker == "user":
                    self.last_commit_ts = event.ts
                self.note("turn_recorded", f"{record.speaker}: {record.text!r}", event.ts)
