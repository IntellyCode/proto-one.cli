from typing import Self

from pydantic import BaseModel, PositiveFloat, PositiveInt, model_validator


class NarratorConfig(BaseModel):
    """The spoken asides over the mind's thinking.

    An aside is phrased from the thinking once it holds at least `excerpt_words` words up to a
    complete sentence, up to `max_asides` per turn, over the last `excerpt_chars` characters of
    that thinking. A phrased aside plays while the mind is still thinking, once Jarvis has been
    silent for `aside_gap_s` and at least `min_gap_s` after the previous aside began. Once
    `wait_after_s` pass from the start of the reply with no answer, one request for a little more
    time plays under the same rule, in place of an aside. A spoken aside holds
    `min_words` to `max_words` words. `max_budget_usd` caps the narrator session of one turn in
    USD.
    """

    enabled: bool
    aside_gap_s: PositiveFloat
    min_gap_s: PositiveFloat
    wait_after_s: PositiveFloat
    excerpt_words: PositiveInt
    max_asides: PositiveInt
    excerpt_chars: PositiveInt
    min_words: PositiveInt
    max_words: PositiveInt
    max_budget_usd: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.min_words <= self.max_words:
            raise ValueError(
                f"narrator needs min_words <= max_words, got {self.min_words}, {self.max_words}"
            )
        return self
