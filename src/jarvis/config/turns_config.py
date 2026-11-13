from pydantic import BaseModel

from jarvis.config.eot_config import EotConfig


class TurnsConfig(BaseModel):
    """Turn timing, the end-of-turn policy and conversation idle timeout.

    `commit_fast_ms`, `commit_late_ms`, `hold_expire_ms`, `p_audio_threshold`
    and `jaw_open_quiet` parameterise the fusion-rule baseline that pause replay scores. Speech
    that stops within `backchannel_ms` of its onset and whose words, heard until
    `backchannel_settle_ms` after its stop, all belong to `words.acknowledgment` is a backchannel.
    `loop_stall_s` is the length of an event-loop stall that the loop watch reports.
    """

    silence_enter_ms: int
    tick_ms: int
    smart_turn_every_ms: int
    conversation_idle_s: int
    smart_turn_threads: int
    eot: EotConfig
    commit_fast_ms: int
    commit_late_ms: int
    hold_expire_ms: int
    p_audio_threshold: float
    jaw_open_quiet: float
    backchannel_ms: int
    backchannel_settle_ms: int
    loop_stall_s: float = 5.0
