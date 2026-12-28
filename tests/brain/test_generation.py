from jarvis.brain.exchange import Exchange
from jarvis.brain.generation import END, Generation
from jarvis.contracts import AnswerUnit, Line
from tests.turns.fakes import RecordingBus


def draft() -> Generation:
    exchange = Exchange(RecordingBus(), always=False)
    return Generation(exchange, None, [Line(text="what day is it")], "U-1")


async def test_a_draft_waits_for_its_verdict_and_any_other_query_is_committed():
    turn = Generation(Exchange(RecordingBus(), always=True), "C-1", [Line(text="open it")])
    news = Generation(Exchange(RecordingBus(), always=False), "C-1", [])
    assert await turn.cleared() and await news.cleared()
    assert (turn.unprompted, news.unprompted, draft().unprompted) == (False, True, False)
    waiting = draft()
    assert not waiting.decided.is_set()
    waiting.decide(False)
    assert not await waiting.cleared()


async def test_speech_waiting_ignores_nothing_and_other_items():
    reply = draft()
    assert not reply.speech_waiting
    reply.queue.put_nowait(AnswerUnit(text="<|nothing|>"))
    reply.queue.put_nowait(RuntimeError("late"))
    assert not reply.speech_waiting
    reply.queue.put_nowait(AnswerUnit(text="Sure."))
    assert reply.speech_waiting


async def test_supersede_drops_the_waiting_units():
    reply = draft()
    reply.queue.put_nowait(AnswerUnit(text="Sure."))
    reply.queue.put_nowait(RuntimeError("late"))
    reply.supersede()
    assert reply.queue.qsize() == 1


async def test_the_outcome_is_the_first_one_and_the_end_closes_the_queue():
    reply = draft()
    reply.mark_ready("words")
    reply.finish()
    assert reply.outcome == "words"
    assert reply.queue.get_nowait() is END
    over = draft()
    over.finish()
    assert over.outcome == "ended"
