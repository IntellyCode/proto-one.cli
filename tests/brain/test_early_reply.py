from jarvis.brain.early_reply import EarlyReply, covers, words
from jarvis.brain.exchange import Exchange
from jarvis.contracts import Heard, HeardRun
from tests.turns.fakes import RecordingBus


def early() -> EarlyReply:
    return EarlyReply("how are", None, Exchange(RecordingBus(), always=True))


def run(text: str, display: str = "Denis") -> HeardRun:
    return HeardRun(
        person_id="owner", display=display, band="known", text=text, start_ts=0.0, end_ts=1.0
    )


def test_covers_a_prefix_in_other_case_and_punctuation():
    assert covers("How are you, Denis?", "how are")
    assert not covers("How are you?", "how is")


def test_words_joins_the_runs_in_spoken_order():
    heard = Heard(runs=[run("How are"), run("you")])
    assert words(heard) == "How are you"


async def test_a_new_early_reply_has_an_unresolved_hold():
    assert not early().hold.done()
