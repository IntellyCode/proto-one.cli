import pytest

from jarvis.config.budget_config import BudgetConfig
from jarvis.contracts import SdkRunRecord
from jarvis.sdk.budget_ledger import BudgetLedger
from tests.fakes import FakeRunSink


def run(role: str, cost_usd: float) -> SdkRunRecord:
    return SdkRunRecord(
        run_id="S-1",
        role=role,
        model="sonnet",
        effort="low",
        job_id="H-1",
        started_ts=0.0,
        finished_ts=1.0,
        num_turns=1,
        cost_usd=cost_usd,
        stop_reason="end_turn",
        is_error=False,
    )


async def test_refuses_once_spending_reaches_the_cap():
    sink = FakeRunSink()
    ledger = BudgetLedger(sink, BudgetConfig(daily_usd={"heartbeat": 1.0}))
    await sink.record(run("heartbeat", 0.6))
    assert await ledger.allows("heartbeat")
    await sink.record(run("heartbeat", 0.4))
    assert not await ledger.allows("heartbeat")


async def test_allows_roles_without_a_cap():
    sink = FakeRunSink()
    ledger = BudgetLedger(sink, BudgetConfig(daily_usd={"heartbeat": 1.0}))
    await sink.record(run("responder", 50.0))
    assert await ledger.allows("responder")


async def test_spent_today_totals_every_role():
    sink = FakeRunSink()
    ledger = BudgetLedger(sink, BudgetConfig(daily_usd={"heartbeat": 1.0}))
    await sink.record(run("heartbeat", 0.6))
    await sink.record(run("responder", 0.4))
    assert await ledger.spent_today() == pytest.approx(1.0)


async def test_allows_every_named_role():
    sink = FakeRunSink()
    ledger = BudgetLedger(sink, BudgetConfig(daily_usd={"heartbeat": 1.0, "verifier": 1.0}))
    await sink.record(run("heartbeat", 0.6))
    await sink.record(run("verifier", 0.6))
    assert await ledger.allows("heartbeat", "verifier")
    await sink.record(run("verifier", 0.4))
    assert not await ledger.allows("heartbeat", "verifier")
