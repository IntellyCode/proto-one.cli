from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import VadFrame
from jarvis.turns.half_duplex import HalfDuplex
from tests.turns.fakes import FakeSpeechInput

AUDIO = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").audio


class Output:
    """Speech output whose playback is `playing` and whose clause is `clause`."""

    def __init__(self):
        self.playing = False
        self.clause: str | None = None

    def is_playing(self) -> bool:
        """Returns `playing`."""
        return self.playing

    def current_clause_text(self) -> str | None:
        """Returns `clause`."""
        return self.clause


def duplex(
    voice_barge_in: bool, echo_cancel: bool
) -> tuple[HalfDuplex, FakeSpeechInput, Output]:
    speech_in, speech_out = FakeSpeechInput(), Output()
    config = AUDIO.model_copy(
        update={"voice_barge_in": voice_barge_in, "echo_cancel": echo_cancel}
    )
    return HalfDuplex(config, speech_in, speech_out), speech_in, speech_out


def frames(start: float, n: int) -> list[VadFrame]:
    return [VadFrame(ts=start + i * 0.032, prob=0.9, rms=0.1, muted=False) for i in range(n)]


def test_mutes_while_playing_and_for_the_tail():
    guard, speech_in, speech_out = duplex(False, False)
    guard.update(0.0)
    assert speech_in.muted == []
    speech_out.playing = True
    guard.update(1.0)
    speech_out.playing = False
    guard.update(1.29)
    assert speech_in.muted == [True]
    guard.update(1.31)
    assert speech_in.muted == [True, False]


def test_voice_barge_in_mode_fires_on_novel_words_heard_during_playback():
    guard, speech_in, speech_out = duplex(True, False)
    speech_out.playing, speech_out.clause = True, "the plan is on page four"
    guard.update(1.0)
    assert (speech_in.barge_in_mode, speech_in.muted) == ([True], [])
    guard.hear(["no", "wait", "stop"])
    assert [guard.barged_in(f) for f in frames(1.0, 17)][-2:] == [False, True]


def test_cleared_words_keep_the_detector_quiet():
    guard, _, speech_out = duplex(True, False)
    speech_out.playing = True
    guard.update(1.0)
    guard.hear(["no", "wait", "stop"])
    guard.clear()
    assert not any(guard.barged_in(f) for f in frames(1.0, 20))


def test_with_echo_cancel_guard_changes_route_to_the_name_search():
    guard, speech_in, speech_out = duplex(True, True)
    guard.update(0.0)
    assert speech_in.echo_listening == []
    speech_out.playing = True
    guard.update(1.0)
    speech_out.playing = False
    guard.update(1.29)
    guard.update(1.31)
    assert speech_in.echo_listening == [True, False]
    assert speech_in.muted == []
    assert speech_in.barge_in_mode == []
