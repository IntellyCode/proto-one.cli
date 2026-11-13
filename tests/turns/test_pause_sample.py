import pytest

from jarvis.turns.pause_sample import PauseSample
from tests.turns.fakes import pause


def stored_eot_2(text: str):
    record = pause("committed", 0.9, text=text)
    features = record.ticks[0]["features"]
    del features["closing_mark"]
    features |= {"last_token_class": "other", "wh_or_aux_question": True}
    return record


@pytest.mark.parametrize(
    ("text", "mark"), [("what is the plan?", "question"), ("so the answer is,", "comma")]
)
def test_a_stored_row_reads_its_closing_mark_from_its_tokens(text: str, mark: str):
    sample = PauseSample.from_record(stored_eot_2(text))
    assert sample.features.closing_mark == mark
    assert sample.features.n_words == 6
    assert (sample.label, sample.resume_ms, sample.p_audio) == ("end", None, 0.9)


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


def test_the_closing_mark_reads_the_tokens_of_the_first_tick():
    record = pause("committed", 0.9, text="what is the plan? and then")
    record.ticks[0]["token_count"] = 5
    sample = PauseSample.from_record(record)
    assert sample.features.closing_mark == "question"


def test_a_row_without_a_token_count_reads_every_stored_token():
    record = pause("committed", 0.9, text="what is the plan? and then")
    sample = PauseSample.from_record(record)
    assert sample.features.closing_mark is None
