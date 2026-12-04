from pydantic import BaseModel, NonNegativeFloat, PositiveFloat


class SpeechConfig(BaseModel):
    """Speech rhythm settings of the spoken reply.

    `paragraph_pause_s` is the mean and `paragraph_pause_sd_s` the standard deviation, in
    seconds, of the silence played between two paragraphs of one reply. Each silence is drawn
    from a normal distribution with these parameters and clipped to two standard deviations
    around the mean.

    `pocket_chars_per_s` and `qwen_chars_per_s` are the speaking rates of the two engines, in
    characters of spoken text per second of audio. A cut through an unsealed clause credits the
    words whose text ends within the audio played at the rate of the engine in use.
    """

    paragraph_pause_s: PositiveFloat
    paragraph_pause_sd_s: NonNegativeFloat
    pocket_chars_per_s: PositiveFloat
    qwen_chars_per_s: PositiveFloat
