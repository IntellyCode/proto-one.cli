import asyncio

import pytest

from jarvis.brain.speech_ledger import SpeechLedger


def opened(ledger: SpeechLedger, count: int) -> list[str]:
    """Opens `count` lines with their text and returns their ids."""
    ids = []
    for number in range(count):
        line = ledger.open(f"toolu-{ledger.mark()}")
        ledger.complete(line.tool_use_id, {"text": f"Line {number}."})
        ids.append(line.id)
    return ids


def test_a_line_opens_queued_and_ids_rise_across_a_reset():
    ledger = SpeechLedger()
    first, second = ledger.open("t-1"), ledger.open("t-2")
    assert [(first.id, first.status), (second.id, second.status)] == [
        ("S1", "queued"),
        ("S2", "queued"),
    ]
    ledger.reset()
    assert ledger.open("t-3").id == "S3"


def test_a_status_change_touches_queued_lines_only():
    ledger = SpeechLedger()
    ids = opened(ledger, 2)
    ledger.played(ids[:1])
    ledger.drop(ids[:1])
    ledger.played(ids)
    assert [line.status for line in ledger.between(0)] == ["played"]


def test_drop_removes_a_draft_s_lines_from_the_session():
    ledger = SpeechLedger()
    ids = opened(ledger, 2)
    ledger.drop(ids)
    assert ledger.between(0) == []
    assert ledger.speak_ids() == {"toolu-0": "S1", "toolu-1": "S2"}


def test_between_returns_the_lines_opened_between_two_marks():
    ledger = SpeechLedger()
    opened(ledger, 1)
    start = ledger.mark()
    ids = opened(ledger, 2)
    end = ledger.mark()
    opened(ledger, 1)
    assert [line.id for line in ledger.between(start, end)] == ids


def test_speak_ids_map_each_call_to_its_speech_id():
    ledger = SpeechLedger()
    opened(ledger, 2)
    ledger.inject("toolu-opener", "On it.")
    assert ledger.speak_ids() == {"toolu-0": "S1", "toolu-1": "S2", "toolu-opener": "S3"}


def test_a_call_without_text_leaves_the_session():
    ledger = SpeechLedger()
    ledger.open("t-1")
    line = ledger.complete("t-1", {})
    assert (line.text, line.status) == (None, "dropped")
    assert ledger.between(0) == []


async def test_answer_matches_handler_calls_to_lines_by_text():
    ledger = SpeechLedger()
    ids = opened(ledger, 2)
    first = await ledger.answer({"text": "Line 0."})
    second = await ledger.answer({"text": "Line 1."})
    assert [first.id, second.id] == ids


async def test_two_calls_answered_in_reverse_order_both_succeed():
    ledger = SpeechLedger()
    ids = opened(ledger, 2)
    second = await ledger.answer({"text": "Line 1."})
    first = await ledger.answer({"text": "Line 0."})
    assert [first.id, second.id] == ids


async def test_identical_texts_answer_in_order():
    ledger = SpeechLedger()
    for number in range(2):
        ledger.open(f"t-{number}")
        ledger.complete(f"t-{number}", {"text": "Same."})
    assert [(await ledger.answer({"text": "Same."})).id for _ in range(2)] == ["S1", "S2"]


async def test_answer_waits_for_the_call_the_stream_has_not_completed():
    ledger = SpeechLedger()
    ledger.open("t-1")
    waiting = asyncio.create_task(ledger.answer({"text": "Soon."}))
    await asyncio.sleep(0.01)
    assert not waiting.done()
    ledger.complete("t-1", {"text": "Soon."})
    assert (await asyncio.wait_for(waiting, 1.0)).id == "S1"


async def test_a_completed_line_whose_handler_never_ran_leaves_the_next_answer_alone():
    ledger = SpeechLedger()
    opened(ledger, 1)
    ledger.abandon()
    ledger.open("t-2")
    ledger.complete("t-2", {"text": "Second."})
    assert (await ledger.answer({"text": "Second."})).id == "S2"


async def test_abandon_drops_incomplete_lines_and_releases_the_waiting_handlers():
    ledger = SpeechLedger()
    ledger.open("t-1")
    waiting = asyncio.create_task(ledger.answer({"text": "Never."}))
    await asyncio.sleep(0.01)
    ledger.abandon()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert ledger.between(0) == []


def test_reset_keeps_the_ids_rising_and_the_lines_still_queued():
    ledger = SpeechLedger()
    ids = opened(ledger, 3)
    ledger.played(ids[:1])
    ledger.drop(ids[1:2])
    ledger.reset()
    assert [line.id for line in ledger.between(0)] == ["S3"]
    assert ledger.mark() == 3
    assert ledger.open("t-n").id == "S4"
    ledger.played(["S3"])
    assert [line.id for line in ledger.between(3)] == ["S4"]
    assert ledger.between(0)[0].status == "played"


def test_an_injected_line_is_queued_with_its_text_and_no_handler_receives_it():
    ledger = SpeechLedger()
    line = ledger.inject("toolu-opener", "On it.")
    assert (line.id, line.status, line.text, line.tool_use_id) == (
        "S1",
        "queued",
        "On it.",
        "toolu-opener",
    )
    assert ledger.mark() == 1
    assert [injected.id for injected in ledger.between(0)] == ["S1"]


async def test_a_handler_call_with_the_text_of_an_injected_line_waits_for_its_own_line():
    ledger = SpeechLedger()
    ledger.inject("toolu-opener", "On it.")
    answer = asyncio.ensure_future(ledger.answer({"text": "On it."}))
    await asyncio.sleep(0)
    assert not answer.done()
    own = ledger.open("toolu-own")
    ledger.complete("toolu-own", {"text": "On it."})
    assert (await answer).id == own.id == "S2"


def test_an_injected_line_survives_the_end_of_its_query():
    ledger = SpeechLedger()
    ledger.inject("toolu-opener", "Here.")
    ledger.abandon()
    assert [(line.id, line.text) for line in ledger.between(0)] == [("S1", "Here.")]
