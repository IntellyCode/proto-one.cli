from pydantic import BaseModel

from jarvis.contracts import TokenClass

CLASS_FEATURES: tuple[TokenClass, ...] = (
    "question",
    "period",
    "filler",
    "conjunction",
    "preposition",
)


class TurnFeatures(BaseModel):
    """What the owner said and how he said it just before a pause, computed once at its onset.

    `last_token_class` is the class of the last word; `wh_or_aux_question` holds when the first
    word is a wh-word or an auxiliary; `short_utterance` holds at 3 words or fewer.
    `pitch_slope_st_s` is the final pitch slope in semitones per second (None when too little is
    voiced) and `rms_drop_db` the level of the second half of the last 0.5 s against the first.
    `final_word_ratio` is the last word's duration over the utterance's mean word duration and
    `rate_ratio` the word rate of the last 2 s over the utterance's mean rate; both are None
    without words.
    """

    last_token_class: TokenClass
    wh_or_aux_question: bool
    n_words: int
    utterance_s: float
    short_utterance: bool
    pitch_slope_st_s: float | None
    rms_drop_db: float
    final_word_ratio: float | None
    rate_ratio: float | None

    def values(self) -> dict[str, float]:
        """Returns the features as named numbers, in the order of the policy weights.

        Each class in `CLASS_FEATURES` is a 0/1 indicator; an unset pitch slope reads 0 and an
        unset ratio reads 1.
        """
        indicators = {name: float(self.last_token_class == name) for name in CLASS_FEATURES}
        return indicators | {
            "wh_or_aux_question": float(self.wh_or_aux_question),
            "n_words": float(self.n_words),
            "utterance_s": self.utterance_s,
            "short_utterance": float(self.short_utterance),
            "pitch_slope_st_s": self.pitch_slope_st_s or 0.0,
            "rms_drop_db": self.rms_drop_db,
            "final_word_ratio": 1.0 if self.final_word_ratio is None else self.final_word_ratio,
            "rate_ratio": 1.0 if self.rate_ratio is None else self.rate_ratio,
        }
