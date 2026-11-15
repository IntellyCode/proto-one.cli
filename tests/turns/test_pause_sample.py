import pytest

from jarvis.turns.pause_sample import PauseSample
from tests.turns.fakes import pause


def test_a_censored_commit_is_an_end_sample():
    record = pause("committed", 0.9).model_copy(update={"censored": True})
    sample = PauseSample.from_record(record)
    assert (sample.label, sample.resume_ms) == ("end", None)


@pytest.mark.parametrize("outcome", ["user_resumed", "committed_then_resumed"])
def test_a_censored_resume_gives_no_sample(outcome: str):
    record = pause(outcome, 0.9, 800).model_copy(update={"censored": True})
    assert PauseSample.from_record(record) is None


def test_a_resumed_row_carries_the_silence_of_the_resume():
    sample = PauseSample.from_record(pause("user_resumed", 0.9, 800))
    assert (sample.label, sample.resume_ms) == ("hold", pytest.approx(800))
