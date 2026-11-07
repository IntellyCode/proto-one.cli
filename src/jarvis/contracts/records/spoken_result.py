from pydantic import BaseModel

from jarvis.contracts.records.playback_cut import PlaybackCut


class SpokenResult(BaseModel):
    """The outcome of one utterance sent to the speaker."""

    utterance_id: str
    text_spoken: str
    first_audio_ts: float | None
    finished_ts: float
    was_stopped: bool
    cut: PlaybackCut | None
