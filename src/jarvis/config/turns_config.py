from pydantic import BaseModel, PositiveFloat, PositiveInt


class TurnsConfig(BaseModel):
    """Turn timing.

    System 1 starts its reply once the speaker has been silent `start_silence_s` after the VAD
    stop; the transcript of the utterance starts `transcript_lead_s` after the stop. The turn
    commits, and the reply starts to play, once the silence reaches `commit_silence_s`. After a
    reply of `<|nothing|>`, the utterance closes as a user turn with no reply when the silence
    reaches `silent_close_s`. A submission of the owner's words is a draft until the words since the
    anchor reach `unit_sentences` complete sentences; each pause sends the words at once and a
    draft is rewound to the anchor and regrown. From `unit_sentences` on the submission is kept,
    and words that follow queue while its reply runs: the queue joins a tool call of that reply
    as a whole unit, cuts the reply at its text, or goes to System 1 when the reply ends, once it
    holds `queue_sentences` sentences, or when the turn commits.
    Speech that starts while Jarvis holds the turn and stops within `backchannel_ms` of its onset
    is complete once `backchannel_settle_ms` have passed since its stop. `loop_stall_s` is the
    length of an event-loop stall that the loop watch reports.
    """

    start_silence_s: PositiveFloat
    silent_close_s: PositiveFloat
    commit_silence_s: PositiveFloat
    unit_sentences: PositiveInt
    queue_sentences: PositiveInt
    tick_ms: int
    backchannel_ms: int
    backchannel_settle_ms: int
    transcript_lead_s: PositiveFloat = 0.15
    loop_stall_s: float = 5.0
