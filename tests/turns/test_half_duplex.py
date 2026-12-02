from pathlib import Path

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.turns.half_duplex import HalfDuplex
from tests.turns.fakes import FakeSpeechInput

AUDIO = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").audio


class Output:
    """Speech output whose playback is `playing`."""

    def __init__(self):
        self.playing = False

    def is_playing(self) -> bool:
        """Returns `playing`."""
        return self.playing


def duplex(echo_cancel: bool) -> tuple[HalfDuplex, FakeSpeechInput, Output]:
    speech_in, speech_out = FakeSpeechInput(), Output()
    config = AUDIO.model_copy(update={"echo_cancel": echo_cancel})
    return HalfDuplex(config, speech_in, speech_out), speech_in, speech_out


def test_mutes_while_playing_and_for_the_tail():
    guard, speech_in, speech_out = duplex(False)
    guard.update(0.0)
    assert speech_in.muted == []
    speech_out.playing = True
    guard.update(1.0)
    speech_out.playing = False
    guard.update(1.29)
    assert speech_in.muted == [True]
    guard.update(1.31)
    assert speech_in.muted == [True, False]


def test_with_echo_cancel_the_guard_marks_echo_listening():
    guard, speech_in, speech_out = duplex(True)
    guard.update(0.0)
    assert speech_in.echo_listening == []
    speech_out.playing = True
    guard.update(1.0)
    speech_out.playing = False
    guard.update(1.29)
    guard.update(1.31)
    assert speech_in.echo_listening == [True, False]
    assert speech_in.muted == []


def test_each_guard_change_logs_its_timing():
    guard, speech_in, speech_out = duplex(True)
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}", level="DEBUG")
    try:
        speech_out.playing = True
        guard.update(1.0)
        speech_out.playing = False
        guard.update(1.31)
    finally:
        logger.remove(sink)
    assert lines == [
        "Half-duplex guard on now=1.000 is_playing=True since_played=0.000\n",
        "Half-duplex guard off now=1.310 is_playing=False since_played=0.310\n",
    ]
