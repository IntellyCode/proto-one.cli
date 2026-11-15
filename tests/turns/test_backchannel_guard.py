from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.turns.backchannel_guard import BackchannelGuard

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = DEFAULTS.turns


def guard() -> BackchannelGuard:
    return BackchannelGuard(TURNS.model_copy(update={"backchannel_ms": 800}))


def test_short_backchannel_words_settle_as_complete():
    subject = guard()
    subject.started(10.0)
    subject.hear("Yeah, right.")
    subject.stopped(10.4)
    assert subject.verdict(10.5) is None
    assert subject.verdict(10.9) == "complete"


def test_words_leave_the_verdict_to_duration():
    subject = guard()
    subject.started(10.0)
    subject.hear("mm wait")
    subject.stopped(10.4)
    assert subject.verdict(10.5) is None
    assert subject.verdict(10.9) == "complete"


def test_speech_reaching_backchannel_ms_is_speech():
    subject = guard()
    subject.started(10.0)
    subject.hear("yeah")
    assert subject.verdict(10.79) is None
    assert subject.verdict(10.8) == "speech"


def test_a_restart_continues_the_speech_from_its_first_onset():
    subject = guard()
    subject.started(10.0)
    subject.stopped(10.3)
    subject.started(10.5)
    assert subject.verdict(10.7) is None
    assert subject.verdict(10.8) == "speech"
    assert subject.onset_ts == 10.0
