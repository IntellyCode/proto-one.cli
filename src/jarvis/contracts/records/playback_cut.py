from pydantic import BaseModel


class PlaybackCut(BaseModel):
    """Where playback stopped.

    `clause_index` is the position of the cut clause among the utterance's clauses, counting
    from zero. `spoken_prefix` is every fully played clause plus the played words of the cut
    clause. `speech_id` is the id of the `speak` call the cut clause belongs to, None when it
    belongs to none. `played_ids` lists the speech ids whose clauses all played in full when the
    cut fell between two clauses.
    """

    utterance_id: str
    clause_index: int
    clause_text: str
    fraction_played: float
    spoken_prefix: str
    speech_id: str | None = None
    played_ids: list[str] = []
