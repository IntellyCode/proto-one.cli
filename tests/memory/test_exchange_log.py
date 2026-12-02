from jarvis.contracts import ExchangeSummary
from jarvis.memory.database import Database
from jarvis.memory.exchange_log import ExchangeLog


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
