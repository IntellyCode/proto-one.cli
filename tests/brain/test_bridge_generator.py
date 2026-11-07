import asyncio
import json

import pytest
from loguru import logger

from jarvis.brain.bridge_generator import BridgeGenerator
from jarvis.brain.bridge_validator import BridgeValidator
from jarvis.config import JarvisConfig
from jarvis.contracts import BridgePort
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.fakes import same_shape
from tests.contracts.samples import BRIDGE_SNAPSHOT, TURN_RECORD
from tests.fakes import FakeClaudeGateway

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)
GOOD = "Hm. Two questions there, really."
PARTIAL = "so what do you think about"
VOICE = "- I speak plainly."


async def voice() -> str:
    return VOICE


def reply(say: str = GOOD, lane: str = "mind") -> list:
    text = json.dumps({"lane": lane, "say": say})
    return [TextDelta(text=text[:10]), TextDelta(text=text[10:]), RESULT]


def snapshot(text: str = PARTIAL):
    return BRIDGE_SNAPSHOT.model_copy(update={"partial_text": text})


async def settle():
    await asyncio.gather(
        *(task for task in asyncio.all_tasks() if task is not asyncio.current_task())
    )


def make_bridge(gateway: FakeClaudeGateway, config: JarvisConfig, owner: str = "Denis"):
    return BridgeGenerator(
        gateway,
        config.bridge,
        BridgeValidator(config.bridge.max_words, config.bridge.social_max_words),
        voice,
        config.paths.config_dir / "prompts" / "bridge.md",
        config.paths.data_dir / "run" / "bridge",
        owner,
    )


@pytest.fixture
async def bridge(gateway: FakeClaudeGateway, config: JarvisConfig):
    bridge = make_bridge(gateway, config)
    yield bridge
    await bridge.close()


async def test_the_prompt_carries_the_voice_the_turns_and_the_words(gateway, config):
    bridge = make_bridge(gateway, config, owner="Theo")
    gateway.script("bridge", reply())
    await bridge.start()
    user = TURN_RECORD.model_copy(update={"speaker": "user", "text": "Hello."})
    bridge.prefetch(snapshot("so what about").model_copy(update={"last_turns": [user]}))
    await settle()
    await bridge.close()
    prompt = gateway.sessions[0].prompts[0]
    assert prompt.startswith(f"How Jarvis talks now:\n{VOICE}\nPrevious turns:\nTheo: Hello.")
    assert 'Theo says to you: "so what about"' in prompt
    assert "Denis" not in prompt


def test_bridge_generator_satisfies_bridge_port():
    assert same_shape(BridgeGenerator, BridgePort, ["prefetch", "take", "cancel"])


async def test_options_match_the_bridge_row(bridge, gateway, config):
    gateway.script("bridge")
    await bridge.start()
    [options] = gateway.opens
    assert options["role"] == "bridge"
    assert options["effort"] == "low"
    assert options["max_turns"] == 1
    assert options["partial"] is True
    assert options["thinking"] == "disabled"
    assert options["system_prompt"] == config.paths.config_dir / "prompts" / "bridge.md"
    assert options["cwd"].is_dir()


async def test_a_prepared_line_covering_the_final_words_is_taken_at_once(bridge, gateway):
    gateway.script("bridge", reply())
    await bridge.start()
    bridge.prefetch(snapshot("so what do you think about it"))
    await settle()
    assert await bridge.take(snapshot("so what do you think about it right now")) == GOOD
    assert len(gateway.sessions[0].prompts) == 1
    assert not bridge.answered(GOOD)


async def test_a_short_utterance_allows_a_quarter_of_its_words_missing(bridge, gateway):
    gateway.script("bridge", reply(), reply("Right, the hearing part."))
    await bridge.start()
    bridge.prefetch(snapshot("hi there can"))
    await settle()
    assert await bridge.take(snapshot("hi there can you hear me")) == "Right, the hearing part."
    assert len(gateway.sessions[0].prompts) == 2


async def test_a_prepared_line_missing_more_than_the_slack_is_replaced_by_a_fresh_query(
    bridge, gateway
):
    gateway.script("bridge", reply(), reply("Right, the second part."))
    await bridge.start()
    bridge.prefetch(snapshot("so what do"))
    await settle()
    taken = await bridge.take(snapshot("so what do you think about it"))
    assert taken == "Right, the second part."
    session = gateway.sessions[0]
    assert len(session.prompts) == 2
    assert '"so what do you think about it"' in session.prompts[1]


async def test_a_prepared_line_one_word_edit_away_is_taken_without_a_fresh_query(
    bridge, gateway
):
    gateway.script("bridge", reply())
    await bridge.start()
    asked = [f"word{i}" for i in range(132)]
    heard = asked[:60] + asked[61:]
    bridge.prefetch(snapshot(" ".join(asked)))
    await settle()
    assert await bridge.take(snapshot(" ".join(heard))) == GOOD
    assert len(gateway.sessions[0].prompts) == 1


@pytest.fixture
async def eager():
    loop = asyncio.get_running_loop()
    factory = loop.get_task_factory()
    loop.set_task_factory(asyncio.eager_task_factory)
    yield
    loop.set_task_factory(factory)


async def test_prefetches_and_fresh_queries_run_under_an_eager_task_factory(
    eager, bridge, gateway
):
    gateway.script("bridge", reply("Right, the first part."), reply(), reply("Right, the urns."))
    await bridge.start()
    bridge.prefetch(snapshot("so what do you think about"))
    await settle()
    bridge.prefetch(snapshot("so what do you think about it then"))
    await settle()
    session = gateway.sessions[0]
    assert len(session.prompts) == 2
    assert await bridge.take(snapshot("so what do you think about it then")) == GOOD
    assert await bridge.take(snapshot("and what about the urns")) == "Right, the urns."
    assert len(session.prompts) == 3


async def test_a_running_prefetch_that_covers_the_words_is_awaited(bridge, gateway):
    gateway.script("bridge", reply())
    await bridge.start()
    bridge.prefetch(snapshot())
    assert await bridge.take(snapshot()) == GOOD
    assert len(gateway.sessions[0].prompts) == 1


async def test_a_social_line_is_the_whole_reply(bridge, gateway):
    gateway.script("bridge", reply("Yes, I can hear you clearly.", "social"))
    await bridge.start()
    bridge.prefetch(snapshot("hi there can you hear me"))
    await settle()
    line = await bridge.take(snapshot("hi there can you hear me"))
    assert line == "Yes, I can hear you clearly."
    assert bridge.answered(line)
    assert not bridge.answered(None)


async def test_a_social_reply_must_hold_every_final_word(bridge, gateway):
    gateway.script(
        "bridge",
        reply("Of course, go ahead.", "social"),
        reply("Yes, I can hear you clearly.", "social"),
    )
    await bridge.start()
    bridge.prefetch(snapshot("hi there can you"))
    await settle()
    assert await bridge.take(snapshot("hi there can you hear me")) == (
        "Yes, I can hear you clearly."
    )
    assert len(gateway.sessions[0].prompts) == 2


@pytest.mark.parametrize(
    "texts",
    [
        [TextDelta(text="Right, that is a good one."), RESULT],
        reply("Yes, the folder lists 2 urns."),
    ],
)
async def test_malformed_or_rejected_replies_leave_no_line_and_warn(bridge, gateway, texts):
    gateway.script("bridge", texts, texts)
    await bridge.start()
    bridge.prefetch(snapshot())
    await settle()
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    assert await bridge.take(snapshot()) is None
    logger.remove(sink)
    assert any("Bridge take" in warning for warning in warnings)


async def test_an_unknown_lane_reads_as_the_mind_lane(bridge, gateway):
    gateway.script("bridge", [TextDelta(text='{"lane": "maybe", "say": "Hm, the urns."}'), RESULT])
    await bridge.start()
    bridge.prefetch(snapshot())
    await settle()
    assert await bridge.take(snapshot()) == "Hm, the urns."
    assert not bridge.answered("Hm, the urns.")


async def test_a_take_past_its_deadline_goes_on_without_a_line(gateway, config):
    slow = config.bridge.model_copy(update={"take_deadline_s": 0.05})
    bridge = make_bridge(gateway, config.model_copy(update={"bridge": slow}))
    session_reply = reply()
    gateway.script("bridge", session_reply)
    await bridge.start()
    session = gateway.sessions[0]
    ask = session.ask

    async def late(prompt: str):
        await asyncio.sleep(0.3)
        async for message in ask(prompt):
            yield message

    session.ask = late
    started = asyncio.get_running_loop().time()
    assert await bridge.take(snapshot()) is None
    assert asyncio.get_running_loop().time() - started < 0.2
    await bridge.close()


async def test_the_lost_line_comes_from_one_fresh_query(bridge, gateway):
    gateway.script("bridge", reply("Sorry, I lost my thread there. Say it again?", "social"))
    await bridge.start()
    assert await bridge.lost(snapshot()) == "Sorry, I lost my thread there. Say it again?"
    assert "lost its thread" in gateway.sessions[0].prompts[0]


async def test_a_lost_line_outside_the_social_lane_is_none(bridge, gateway):
    gateway.script("bridge", reply("Right, the basics of that."))
    await bridge.start()
    assert await bridge.lost(snapshot()) is None


async def test_a_prefetch_holds_when_the_running_query_covers_the_offered_words(
    bridge, gateway
):
    gateway.script("bridge", reply("Right, the first part."), reply())
    await bridge.start()
    bridge.prefetch(snapshot("first partial"))
    await asyncio.sleep(0)
    bridge.prefetch(snapshot("first partial and"))
    bridge.prefetch(snapshot("first partial and more"))
    await settle()
    session = gateway.sessions[0]
    assert session.interrupts == 0
    assert len(session.prompts) == 2
    assert '"first partial and"' in session.prompts[1]
    assert await bridge.take(snapshot("first partial and more")) == GOOD


async def test_the_fresh_query_of_take_interrupts_a_prefetch_that_misses_the_words(
    bridge, gateway
):
    slow = [TextDelta(text=f"word{i} ") for i in range(10)] + [RESULT]
    gateway.script("bridge", slow, reply())
    await bridge.start()
    bridge.prefetch(snapshot("so"))
    await asyncio.sleep(0)
    assert await bridge.take(snapshot("so what do you think about it then")) == GOOD
    assert gateway.sessions[0].interrupts == 1


async def test_a_rejected_line_gives_way_to_its_first_sentence(bridge, gateway):
    gateway.script("bridge", reply("Home bias in the folder, right. I'll dig into it properly."))
    await bridge.start()
    bridge.prefetch(snapshot())
    await settle()
    assert await bridge.take(snapshot()) == "Home bias in the folder, right."


async def test_cancel_discards_the_running_prefetch(bridge, gateway):
    gateway.script("bridge", reply())
    await bridge.start()
    bridge.prefetch(snapshot())
    await asyncio.sleep(0)
    await bridge.cancel()
    assert gateway.sessions[0].interrupts == 1


async def test_a_failed_spare_keeps_the_old_session_serving(bridge, gateway):
    gateway.script("bridge", *(reply() for _ in range(26)))
    await bridge.start()
    for _ in range(26):
        bridge.prefetch(snapshot())
        others = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        await asyncio.gather(*others, return_exceptions=True)
    assert len(gateway.opens) == 3
    assert len(gateway.sessions) == 1
    assert len(gateway.sessions[0].prompts) == 26
    assert await bridge.take(snapshot()) == GOOD
    await bridge.close()
    assert gateway.sessions[0].closed


def fail_first_ask(session):
    ask = session.ask
    failed = []

    async def failing(prompt: str):
        if not failed:
            failed.append(prompt)
            raise RuntimeError("CLI died")
        async for message in ask(prompt):
            yield message

    session.ask = failing


async def test_a_failed_prefetch_is_logged_once_and_the_next_starts_fresh(bridge, gateway):
    gateway.script("bridge", reply())
    await bridge.start()
    fail_first_ask(gateway.sessions[0])
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    bridge.prefetch(snapshot())
    await settle()
    bridge.prefetch(snapshot())
    await settle()
    logger.remove(sink)
    assert len(errors) == 1 and "Bridge prefetch failed" in errors[0]
    assert len(gateway.sessions[0].prompts) == 1
    assert await bridge.take(snapshot()) == GOOD


async def test_close_closes_the_session_after_a_failed_prefetch(bridge, gateway):
    gateway.script("bridge", reply())
    await bridge.start()
    fail_first_ask(gateway.sessions[0])
    bridge.prefetch(snapshot())
    await settle()
    await bridge.close()
    assert gateway.sessions[0].closed


async def test_close_closes_the_session_when_interrupt_raises(bridge, gateway):
    gateway.script("bridge", reply())
    await bridge.start()
    session = gateway.sessions[0]

    async def failing_interrupt():
        raise RuntimeError("CLI died")

    session.interrupt = failing_interrupt
    bridge.prefetch(snapshot())
    await asyncio.sleep(0)
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await bridge.close()
    logger.remove(sink)
    assert session.closed
    assert any("Bridge prefetch cancel failed" in error for error in errors)


async def test_close_after_a_failed_connect_logs_nothing(bridge, gateway):
    with pytest.raises(IndexError):
        await bridge.start()
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await bridge.close()
    await bridge.close()
    logger.remove(sink)
    assert errors == []


async def test_concurrent_prefetches_before_start_share_one_session(bridge, gateway):
    gateway.script("bridge", reply(), reply())
    opened = asyncio.Event()
    release = asyncio.Event()
    original_open = bridge._open

    async def slow_open():
        opened.set()
        await release.wait()
        return await original_open()

    bridge._open = slow_open
    bridge.prefetch(snapshot("one two three four five six"))
    bridge.prefetch(snapshot("six five four three two one"))
    queries = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    runner = asyncio.gather(*queries)
    await opened.wait()
    release.set()
    await runner

    assert len(gateway.opens) == 1
    assert len(gateway.sessions) == 1
    assert len(gateway.sessions[0].prompts) == 1

    bridge.prefetch(snapshot("now seven eight nine ten words"))
    await settle()
    assert len(gateway.opens) == 1
    assert len(gateway.sessions[0].prompts) == 2


async def test_session_recycles_after_25_queries(bridge, gateway):
    gateway.script("bridge", *(reply() for _ in range(25)))
    gateway.script("bridge", reply())
    await bridge.start()
    for _ in range(25):
        bridge.prefetch(snapshot())
        await settle()
    assert len(gateway.opens) == 2
    assert not gateway.sessions[0].closed
    bridge.prefetch(snapshot())
    await settle()
    assert gateway.sessions[0].closed
    assert len(gateway.sessions[0].prompts) == 25
    assert len(gateway.sessions[1].prompts) == 1
    assert await bridge.take(snapshot()) == GOOD
