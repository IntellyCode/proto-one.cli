from typing import NamedTuple


class ClauseState(NamedTuple):
    """What the player reports about one clause.

    `fraction` is the share of the clause played, `sealed` is true once its final marker
    arrived, and `finished` is true once every sample it received has played and it is sealed.
    `played_s` is the seconds of the clause's own audio that played.
    """

    fraction: float
    sealed: bool
    finished: bool
    played_s: float = 0.0


UNPLAYED = ClauseState(0.0, False, False)
