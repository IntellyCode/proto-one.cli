from jarvis.brain.exchange import Exchange
from jarvis.brain.reply import Reply, words
from jarvis.contracts import AnswerUnit, Heard, HeardRun
from tests.turns.fakes import RecordingBus


def early() -> Reply:
    return Reply(Exchange(RecordingBus(), always=True), None, "early", "how are", 10.0)


def run(text: str, display: str = "Denis") -> HeardRun:
    return HeardRun(
        person_id="owner", display=display, band="known", text=text, start_ts=0.0, end_ts=1.0
    )


def test_words_joins_the_runs_in_spoken_order():
    heard = Heard(runs=[run("How are"), run("you")])
    assert words(heard) == "How are you"


async def test_a_new_early_reply_has_an_unresolved_hold():
    assert not early().hold.done()


async def test_an_early_reply_is_deferred_and_a_live_one_is_not():
    live = Reply(Exchange(RecordingBus(), always=True), "C-1", "live")
    assert early().deferred
    assert not live.deferred
    assert (live.words, live.audio_end_ts, live.generating, live.steers, live.cut) == (
        "",
        0.0,
        False,
        [],
        False,
    )


async def test_adopt_moves_an_early_reply_live_and_resolves_the_hold_true():
    reply = early()
    reply.adopt()
    assert reply.state == "live"
    assert reply.hold.result() is True
    assert not reply.deferred


async def test_withdraw_moves_an_early_reply_withdrawn_and_resolves_the_hold_false():
    reply = early()
    reply.withdraw()
    assert reply.state == "withdrawn"
    assert reply.hold.result() is False
    assert reply.deferred


async def test_drop_units_keeps_the_end_marker_and_an_error_in_order():
    reply = early()
    end, error = object(), RuntimeError("failed")
    for item in (AnswerUnit(text="One. "), error, AnswerUnit(text="Two. "), end):
        reply.queue.put_nowait(item)
    reply.drop_units()
    assert [reply.queue.get_nowait() for _ in range(reply.queue.qsize())] == [error, end]
