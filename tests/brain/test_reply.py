from jarvis.brain.exchange import Exchange
from jarvis.brain.reply import Reply, join_heard
from jarvis.contracts import AnswerUnit, Heard, HeardRun
from tests.turns.fakes import RecordingBus


def listening() -> Reply:
    return Reply(Exchange(RecordingBus(), always=False), None, "listening", "U-1", 10.0)


async def test_a_listening_reply_is_deferred_and_a_live_one_is_not():
    live = Reply(Exchange(RecordingBus(), always=True), "C-1", "live")
    assert listening().deferred
    assert listening().listened
    assert not live.deferred
    assert not live.listened
    assert (live.audio_end_ts, live.generating, live.cut) == (0.0, False, False)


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


async def test_ready_keeps_its_first_outcome():
    reply = listening()
    reply.mark_ready("words")
    reply.mark_ready("nothing")
    assert reply.outcome == "words"


def heard(text: str) -> Heard:
    run = HeardRun(
        person_id="owner", display="Alex", band="known", text=text, start_ts=0.0, end_ts=1.0
    )
    return Heard(runs=[run])


async def test_a_lowercase_part_joins_a_part_ending_in_one_full_stop():
    parts = [heard("main branch."), heard("and not on lean.")]
    assert [run.text for run in join_heard(parts).runs] == ["main branch", "and not on lean."]
    assert parts[0].runs[0].text == "main branch."


async def test_other_parts_stay_as_written():
    texts = ["Really?", "and e.g.", "then...", "Next idea.", "Last."]
    assert [run.text for run in join_heard([heard(text) for text in texts]).runs] == texts
