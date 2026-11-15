from jarvis.brain.exchange import Exchange
from jarvis.brain.reply import Reply
from tests.turns.fakes import RecordingBus


def early() -> Reply:
    return Reply(Exchange(RecordingBus(), always=True), None, "early", "how are", 10.0)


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
