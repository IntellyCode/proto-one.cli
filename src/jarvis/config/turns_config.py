from pydantic import BaseModel, PositiveFloat


class TurnsConfig(BaseModel):
    """Turn timing and the conversation idle timeout.

    System 1 starts its reply once the speaker has been silent `start_silence_s` after the VAD
    stop; the transcript of the utterance starts `transcript_lead_s` after the stop. After a
    reply of `<|nothing|>`, the utterance closes as a user turn with no reply when the silence
    reaches `silent_close_s`. `commit_fast_ms`, `commit_late_ms`, `hold_expire_ms`,
    `p_audio_threshold` and `jaw_open_quiet` parameterise the fusion rule. Speech that starts
    while Jarvis holds the turn and stops within `backchannel_ms` of its onset is complete once
    `backchannel_settle_ms` have passed since its stop. `loop_stall_s` is the length of an
    event-loop stall that the loop watch reports.
    """

    start_silence_s: PositiveFloat
    silent_close_s: PositiveFloat
    tick_ms: int
    conversation_idle_s: int
    commit_fast_ms: int
    commit_late_ms: int
    hold_expire_ms: int
    p_audio_threshold: float
    jaw_open_quiet: float
    backchannel_ms: int
    backchannel_settle_ms: int
    transcript_lead_s: PositiveFloat = 0.15
    loop_stall_s: float = 5.0
