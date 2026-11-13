from pydantic import BaseModel


class PlaybackCut(BaseModel):
    """Where playback stopped.

    `clause_index` is the position of the cut clause among the utterance's clauses, counting from
    zero. `spoken_prefix` is every fully played clause plus the played words of the cut clause.
    """

    utterance_id: str
    clause_index: int
    clause_text: str
    fraction_played: float
    spoken_prefix: str

    @property
    def heard_words(self) -> str:
        """The words of the cut clause that played before the cut."""
        words = self.clause_text.split()
        return " ".join(words[: round(self.fraction_played * len(words))])
