from jarvis.brain.exchange import Exchange
from jarvis.brain.reply import YIELDED, Reply
from jarvis.contracts import AnswerUnit
from tests.turns.fakes import RecordingBus


def listening() -> Reply:
    return Reply(Exchange(RecordingBus(), always=False), None, "listening", "U-1", 10.0)


async def test_a_listening_reply_is_deferred_and_a_live_one_is_not():
    live = Reply(Exchange(RecordingBus(), always=True), "C-1", "live")
    assert listening().deferred
    assert listening().listened
    assert not live.deferred
    assert not live.listened
    assert (live.audio_end_ts, live.generating, live.steers, live.cut) == (0.0, False, [], False)


async def test_speech_waiting_ignores_nothing_and_other_items():
    reply = listening()
    assert not reply.speech_waiting
    reply.queue.put_nowait(AnswerUnit(text="<|nothing|>"))
    reply.queue.put_nowait(RuntimeError("late"))
    assert not reply.speech_waiting
    reply.queue.put_nowait(AnswerUnit(text="Sure."))
    assert reply.speech_waiting


async def test_supersede_drops_the_units_and_reports_whether_speech_was_among_them():
    reply = listening()
    reply.queue.put_nowait(AnswerUnit(text="<|nothing|>"))
    assert not reply.supersede()
    reply.queue.put_nowait(AnswerUnit(text="Sure."))
    reply.queue.put_nowait(RuntimeError("late"))
    assert reply.supersede()
    assert reply.queue.qsize() == 1


async def test_a_new_piece_clears_ready_and_names_the_latest_utterance():
    reply = listening()
    reply.mark_ready("tool")
    reply.piece("U-2", 12.0)
    assert (reply.ready.is_set(), reply.outcome, reply.utterance_id, reply.audio_end_ts) == (
        False,
        None,
        "U-2",
        12.0,
    )
    reply.mark_ready("words")
    reply.mark_ready("nothing")
    assert reply.outcome == "words"


async def test_forget_yield_removes_only_the_yield_markers():
    reply = listening()
    reply.queue.put_nowait(AnswerUnit(text="Sure."))
    reply.queue.put_nowait(YIELDED)
    reply.forget_yield()
    assert reply.queue.qsize() == 1
