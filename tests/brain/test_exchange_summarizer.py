import asyncio
import shutil

from jarvis.brain.exchange_summarizer import ExchangeSummarizer
from jarvis.contracts import ExchangeRecorded, ExchangeSummary
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.conftest import REPO_CONFIG

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.01, stop_reason="end_turn", is_error=False, result=""
)
ACTION = '[Action]: mail_search({"query": "invoice"}) -> 3 messages, one from Alex'


def install_prompt(config):
    prompts = config.paths.config_dir / "prompts"
    shutil.copy(REPO_CONFIG / "prompts" / "exchange_summary.md", prompts)


async def settled(memory, count: int) -> list[ExchangeSummary]:
    """Returns the stored summaries once there are `count`, yielding to the loop meanwhile."""
    for _ in range(200):
        summaries = [item for _, item in await memory.exchanges.after(0)]
        if len(summaries) >= count:
            return summaries
        await asyncio.sleep(0.01)
    return summaries


async def test_an_exchange_with_tool_calls_stores_one_summary(
    bus, gateway, prompts, memory, config
):
    install_prompt(config)
    gateway.script(
        "exchange",
        [TextDelta(text="Jarvis searched mail. "), TextDelta(text="Alex wrote about it."), RESULT],
    )
    summarizer = ExchangeSummarizer(
        bus, gateway, prompts, memory.exchanges, memory.turns, config.responder.exchange_budget_usd
    )
    task = asyncio.create_task(summarizer.run())
    await asyncio.sleep(0)
    bus.publish(
        ExchangeRecorded(
            ts=100.0,
            conversation_id="C-1",
            turn_id="T-1",
            lines=["[Said aloud]: Found it.", ACTION],
        )
    )
    [stored] = await settled(memory, 1)
    task.cancel()
    assert stored == ExchangeSummary(
        ref="T-1",
        conversation_id="C-1",
        ts=100.0,
        summary="Jarvis searched mail. Alex wrote about it.",
    )
    [options] = gateway.opens
    assert (options["role"], options["effort"], options["job_id"]) == (
        "exchange",
        "low",
        "exchange-summary",
    )
    assert options["max_budget_usd"] == config.responder.exchange_budget_usd
    assert gateway.sessions[0].prompts == ["[Said aloud]: Found it.\n" + ACTION]


async def test_an_exchange_without_tool_calls_asks_nothing(bus, gateway, prompts, memory, config):
    install_prompt(config)
    gateway.script("exchange", [TextDelta(text="Done."), RESULT])
    summarizer = ExchangeSummarizer(
        bus, gateway, prompts, memory.exchanges, memory.turns, config.responder.exchange_budget_usd
    )
    task = asyncio.create_task(summarizer.run())
    await asyncio.sleep(0)
    bus.publish(
        ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id="T-1", lines=["[Said aloud]: Hi."])
    )
    bus.publish(ExchangeRecorded(ts=2.0, conversation_id="C-1", turn_id="T-2", lines=[ACTION]))
    [stored] = await settled(memory, 1)
    task.cancel()
    assert stored.ref == "T-2"
    assert [options["job_id"] for options in gateway.opens] == ["exchange-summary"]


async def test_an_error_reply_stores_nothing(bus, gateway, prompts, memory, config):
    install_prompt(config)
    gateway.script("exchange", [RESULT.model_copy(update={"is_error": True})])
    summarizer = ExchangeSummarizer(
        bus, gateway, prompts, memory.exchanges, memory.turns, config.responder.exchange_budget_usd
    )
    task = asyncio.create_task(summarizer.run())
    await asyncio.sleep(0)
    bus.publish(ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id="T-1", lines=[ACTION]))
    for _ in range(200):
        if gateway.sessions and gateway.sessions[0].closed:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    task.cancel()
    assert await memory.exchanges.after(0) == []
    assert gateway.sessions[0].closed


async def test_drain_waits_for_a_running_summary(bus, gateway, prompts, memory, config):
    install_prompt(config)
    gateway.script("exchange", [TextDelta(text="Searched mail."), RESULT])
    summarizer = ExchangeSummarizer(
        bus, gateway, prompts, memory.exchanges, memory.turns, config.responder.exchange_budget_usd
    )
    task = asyncio.create_task(summarizer.run())
    await asyncio.sleep(0)
    bus.publish(ExchangeRecorded(ts=1.0, conversation_id="C-1", turn_id="T-1", lines=[ACTION]))
    await asyncio.sleep(0)
    await summarizer.drain()
    task.cancel()
    assert [item.summary for _, item in await memory.exchanges.after(0)] == ["Searched mail."]


async def test_an_exchange_inside_an_off_the_record_span_stores_no_summary(
    bus, gateway, prompts, memory, config
):
    install_prompt(config)
    gateway.script("exchange", [TextDelta(text="Searched."), RESULT])
    await memory.conversations.open("C-1", 1.0)
    await memory.turns.begin_off_record("C-1")
    summarizer = ExchangeSummarizer(
        bus, gateway, prompts, memory.exchanges, memory.turns, config.responder.exchange_budget_usd
    )
    task = asyncio.create_task(summarizer.run())
    await asyncio.sleep(0)
    bus.publish(
        ExchangeRecorded(
            ts=100.0,
            conversation_id="C-1",
            turn_id="T-1",
            lines=["[Said aloud]: Found it.", ACTION],
        )
    )
    await asyncio.sleep(0.05)
    task.cancel()
    assert gateway.opens == []
    assert await memory.exchanges.after(0) == []
