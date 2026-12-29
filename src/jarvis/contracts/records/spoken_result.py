from pydantic import BaseModel

from jarvis.contracts.records.playback_cut import PlaybackCut


class SpokenResult(BaseModel):
    """The outcome of one utterance sent to the speaker.

    `played_ids` lists the speech ids whose clauses all played in full, in spoken order. `failed`
    marks an utterance the voice broke off after words sounded.
    """

    utterance_id: str
    text_spoken: str
    first_audio_ts: float | None
    finished_ts: float
    was_stopped: bool
    cut: PlaybackCut | None
    played_ids: list[str] = []
    failed: bool = False
