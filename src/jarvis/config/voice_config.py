from typing import Self

from pydantic import (
    BaseModel,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)

from jarvis.contracts.literals import Effort


class VoiceConfig(BaseModel):
    """The session that words every spoken clause of a turn.

    The session runs at `effort`, in `thinking` mode, with at most `max_turns` model turns per
    query, as the model of `roles.voice`.
    `max_budget_usd` caps the session in USD. `style_items` is the number of strongest `voice`
    traits the style carries after the `Voice` section of `core.md`.

    `retries` is the number of further attempts at one clause after a query failure, an empty
    reply or `SKIP`, and `retry_backoff_s` is the wait before the first retry; each further wait
    doubles. `connection_line` holds the variants of the line spoken when every attempt meets a
    connection, timeout or API failure, chosen in rotation.

    `spoken_record_enabled` carries what the voice spoke across the conversation into the mind's
    next turn, every assistant turn in order.

    At commit the session is asked for one short opening line from the words heard alone, one
    attempt: an empty reply leaves the turn to the thinking and the answer.

    The asides over the mind's thinking run from `enabled`: the first is phrased from the thinking
    as soon as it holds the validator's `min_words`, and later ones once the thinking holds at
    least `excerpt_words` words up to a complete sentence, up to `max_asides` per turn, over the
    last `excerpt_chars` characters of that thinking. The first phrased aside plays as soon as it
    exists; later ones play once Jarvis has been silent for `aside_gap_s` and at least `min_gap_s`
    after the previous aside began. Once `wait_after_s` pass from the start of the reply with no
    answer, one request for a little more time plays under the same rule, in place
    of an aside. A spoken aside holds `min_words` to `max_words` words.

    `carry_verbatim`, `handover_at`, `force_at` and `context_window` count tokens. A session
    whose reported context reaches `handover_at` hands over to a new session seeded with a
    summary and the most recent `carry_verbatim` tokens of its lines; at `force_at` the handover
    runs from the carried tokens. `summary_budget_usd` caps one handover summary session in USD.
    The four satisfy `carry_verbatim < handover_at < force_at < context_window`.
    """

    effort: Effort
    thinking: str
    max_turns: PositiveInt
    max_budget_usd: PositiveFloat
    style_items: PositiveInt
    retries: NonNegativeInt
    retry_backoff_s: NonNegativeFloat
    connection_line: list[str] = Field(min_length=1)
    spoken_record_enabled: bool
    enabled: bool
    aside_gap_s: PositiveFloat
    min_gap_s: PositiveFloat
    wait_after_s: PositiveFloat
    excerpt_words: PositiveInt
    max_asides: PositiveInt
    excerpt_chars: PositiveInt
    min_words: PositiveInt
    max_words: PositiveInt
    carry_verbatim: PositiveInt
    handover_at: PositiveInt
    force_at: PositiveInt
    context_window: PositiveInt
    summary_budget_usd: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.min_words <= self.max_words:
            raise ValueError(
                f"voice needs min_words <= max_words, got {self.min_words}, {self.max_words}"
            )
        if not self.carry_verbatim < self.handover_at < self.force_at < self.context_window:
            raise ValueError(
                "voice needs carry_verbatim < handover_at < force_at < context_window, got "
                f"{self.carry_verbatim}, {self.handover_at}, {self.force_at}, "
                f"{self.context_window}"
            )
        return self
