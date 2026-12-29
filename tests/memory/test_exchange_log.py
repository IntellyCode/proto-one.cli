from jarvis.contracts import ExchangeSummary
from jarvis.memory.database import Database
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.turn_log import TurnLog
from tests.memory.samples import turn


def summary(ref: str, ts: float) -> ExchangeSummary:
    return ExchangeSummary(ref=ref, conversation_id="C-1", ts=ts, summary=f"{ref} summary.")


async def test_after_returns_the_summaries_in_row_order_with_their_row_ids(database: Database):
    log = ExchangeLog(database)
    await log.append(summary("T-2", 20.0))
    await log.append(summary("T-1", 10.0))
    await log.append(summary("T-3", 30.0))
    rows = await log.after(0)
    assert [(row_id, item.ref) for row_id, item in rows] == [(1, "T-2"), (2, "T-1"), (3, "T-3")]
    assert [item.ref for _, item in await log.after(1)] == ["T-1", "T-3"]
    assert await log.after(3) == []


async def test_two_summaries_of_one_ref_are_both_kept(database: Database):
    log = ExchangeLog(database)
    await log.append(summary("T-1", 10.0))
    await log.append(summary("T-1", 11.0))
    assert [item.ts for _, item in await log.after(0)] == [10.0, 11.0]


async def test_a_summary_of_an_off_the_record_turn_is_left_out_by_turn_id(
    database: Database, conversations
):
    turns = TurnLog(database)
    await turns.append(turn("T-1", "C-1", 10.0, "between us", off_record=True))
    await turns.append(turn("T-2", "C-1", 20.0, "on the record"))
    log = ExchangeLog(database)
    await log.append(summary("T-1", 10.5))
    await log.append(summary("T-2", 20.5))
    assert [item.ref for _, item in await log.after(0)] == ["T-2"]
    assert [item.ref for item in await log.between(0.0, 100.0)] == ["T-2"]


async def test_a_summary_of_an_off_the_record_turn_is_left_out_by_utterance_id(
    database: Database, conversations
):
    turns = TurnLog(database)
    await turns.append(turn("T-1", "C-1", 10.0, "between us", off_record=True, utterance_id="U-1"))
    await turns.append(turn("T-2", "C-1", 20.0, "on the record", utterance_id="U-2"))
    log = ExchangeLog(database)
    await log.append(summary("U-1", 10.5))
    await log.append(summary("U-2", 20.5))
    assert [item.ref for _, item in await log.after(0)] == ["U-2"]


async def test_a_summary_without_a_turn_is_kept(database: Database):
    log = ExchangeLog(database)
    await log.append(summary("T-9", 10.0))
    assert [item.ref for _, item in await log.after(0)] == ["T-9"]


async def test_between_returns_the_summaries_of_a_span_in_time_order(database: Database):
    log = ExchangeLog(database)
    await log.append(summary("T-2", 20.0))
    await log.append(summary("T-1", 10.0))
    await log.append(summary("T-3", 30.0))
    assert [item.ref for item in await log.between(10.0, 30.0)] == ["T-1", "T-2"]
