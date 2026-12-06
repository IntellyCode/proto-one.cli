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
    `spoken_prefix` is every fully played clause plus the played words of the cut clause.
    `speech_id` is the id of the `speak` call the cut clause belongs to, None when it belongs to
    none, and `speech_prefix` is the played words of that call alone. `played_ids` lists the
    speech ids whose clauses all played in full when the cut fell between two clauses.
    """

    utterance_id: str
    clause_index: int
    clause_text: str
    fraction_played: float
    spoken_prefix: str
    unsealed: bool = False
    speech_id: str | None = None
    speech_prefix: str = ""
    played_ids: list[str] = []
