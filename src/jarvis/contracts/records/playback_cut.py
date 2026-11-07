from pydantic import BaseModel


class PlaybackCut(BaseModel):
    """Where playback stopped.

    `spoken_prefix` is every fully played clause plus the played words of the cut clause.
    """

    utterance_id: str
    clause_text: str
    fraction_played: float
    spoken_prefix: str
