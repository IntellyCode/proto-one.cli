from pydantic import BaseModel, PositiveFloat, PositiveInt


class BridgeConfig(BaseModel):
    """The fast voice that takes the floor at commit and routes the turn.

    A prefetch starts once a partial holds `min_words` words, at most every `restart_every_s`
    while the owner speaks and on every new partial once the pause opens. A prepared line is
    fresh when its partial differs from the owner's final words by at most `cover_slack` word
    edits.
    A floor-taking line holds at most `max_words` words and a social reply at most
    `social_max_words`. At commit the line waits at most `take_deadline_s`. The session is
    replaced after `recycle_after` queries.
    """

    enabled: bool
    min_words: int
    restart_every_s: float
    cover_slack: PositiveInt
    take_deadline_s: PositiveFloat
    max_words: int
    social_max_words: PositiveInt
    recycle_after: int
    clip_bank: bool
