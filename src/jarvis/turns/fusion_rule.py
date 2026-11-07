from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import EndOfTurnMode
from jarvis.turns.fusion_inputs import FusionInputs
from jarvis.turns.fusion_verdict import FusionVerdict

WAIT = FusionVerdict(action="wait", mode=None, reason="waiting")


class FusionRule:
    """The hand-written end-of-turn rule over silence, Smart Turn and face cues.

    `p_audio` counts as finished above `p_audio_threshold`; a missing score counts as unfinished.
    In `user_paused` the rule commits `confident` from `commit_fast_ms` when the gaze is anywhere
    but away (a missing face included) and `late_commit` from `commit_late_ms` whatever the gaze;
    it holds when the speaker is unfinished or shows the planning face (gaze away, jaw below
    `jaw_open_quiet`, brows lowering). In `user_thinking` it commits `gaze_commit` when the gaze
    returns to the agent with a finished score, and `hold_expired` from `hold_expire_ms`.
    """

    def __init__(self, config: TurnsConfig):
        self._config = config

    def decide(self, inputs: FusionInputs) -> FusionVerdict:
        """Returns the verdict for one tick."""
        config = self._config
        silence = inputs.silence_ms
        face = inputs.face
        finished = inputs.p_audio is not None and inputs.p_audio > config.p_audio_threshold
        if inputs.state == "user_thinking":
            if face.gaze_returned_to_agent and finished:
                return _commit("gaze_commit", "gaze returned to the agent")
            if silence >= config.hold_expire_ms:
                return _commit("hold_expired", "hold expired")
            return WAIT
        if silence >= config.commit_fast_ms and finished and face.gaze != "away":
            return _commit("confident", "finished and facing the agent or screen")
        if silence >= config.commit_late_ms and finished:
            return _commit("late_commit", "finished after a long silence")
        if not finished:
            return FusionVerdict(action="hold", mode=None, reason="unfinished")
        planning = (
            face.gaze == "away"
            and face.jaw_open is not None
            and face.jaw_open < config.jaw_open_quiet
            and face.brow_lowerer_slope is not None
            and face.brow_lowerer_slope > 0
        )
        if planning:
            return FusionVerdict(action="hold", mode=None, reason="planning face")
        return WAIT


def _commit(mode: EndOfTurnMode, reason: str) -> FusionVerdict:
    return FusionVerdict(action="commit", mode=mode, reason=reason)
