import math

from pydantic import BaseModel


def words_heard(fraction: float, total: int, unsealed: bool) -> int:
    """Returns how many of `total` words a cut at `fraction` credits.

    A sealed clause credits `round(fraction * total)` words. An unsealed clause credits the
    floor of `fraction * total`, at most one word fewer than `total`.
    """
    if unsealed:
        return min(math.floor(fraction * total), total - 1)
    return round(fraction * total)


class PlaybackCut(BaseModel):
    """Where playback stopped.

    `clause_index` is the position of the cut clause among the utterance's clauses, counting
    from zero. `unsealed` is true when the cut clause still waited for its final marker.
    `spoken_prefix` is every fully played clause plus the played words of the cut clause, and
    `heard_words` is those played words, both counted by `words_heard`.
    """

    utterance_id: str
    clause_index: int
    clause_text: str
    fraction_played: float
    spoken_prefix: str
    unsealed: bool = False

    @property
    def heard_words(self) -> str:
        """The words of the cut clause that played before the cut."""
        words = self.clause_text.split()
        return " ".join(words[: words_heard(self.fraction_played, len(words), self.unsealed)])
