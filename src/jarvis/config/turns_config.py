from pydantic import BaseModel, PositiveFloat


class TurnsConfig(BaseModel):
    """Turn timing.

    System 1 starts its reply once the speaker has been silent `start_silence_s` after the VAD
    stop; the transcript of the utterance starts `transcript_lead_s` after the stop. The turn
    commits, and the reply starts to play, once the silence reaches `commit_silence_s`. After a
    reply of `<|nothing|>`, the utterance closes as a user turn with no reply when the silence
    reaches `silent_close_s`. Every submission of the owner's words is a draft until the turn
    commits; each pause sends System 1 the whole utterance since the last committed turn, and a
    draft is rewound to that anchor and regrown.
    Speech that starts while Jarvis holds the turn and stops within `backchannel_ms` of its onset
    is complete once `backchannel_settle_ms` have passed since its stop. `loop_stall_s` is the
    length of an event-loop stall that the loop watch reports. New words over a committed reply
    wait up to `step_wait_s` for its executing tool call to answer before the interrupt cancels
    the call.
    """

    start_silence_s: PositiveFloat
    silent_close_s: PositiveFloat
    commit_silence_s: PositiveFloat
    tick_ms: int
    backchannel_ms: int
    backchannel_settle_ms: int
    transcript_lead_s: PositiveFloat = 0.15
    loop_stall_s: float = 5.0
    step_wait_s: PositiveFloat
