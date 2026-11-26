import asyncio
import re
import time
from pathlib import Path

import pytest
from claude_agent_sdk import tool

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import (
    AnswerUnit,
    Heard,
    HeardRun,
    Injection,
    SubagentFinished,
    TurnRecord,
)
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import turn

ECONOMICS = (
    "Here's a hard one from the ambiguity literature. If investors are ambiguity averse in the "
    "maxmin sense, can that alone explain why they hold so few assets, even when diversifying "
    "costs nothing? And does the effect survive once they can learn about the returns over time?"
)


@pytest.mark.sdk
async def test_a_hard_question_through_the_responder(tmp_path: Path):
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={
            "paths": defaults.paths.model_copy(update={"data_dir": tmp_path}),
        }
    )
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    policy = WorkerPolicy(
        AccessConfig(deny_read=[]),
        config.paths.model_copy(
            update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
        ),
        tmp_path,
    )
    brain = Brain(config, gateway, memory, bus, owner(), policy=policy)
    await brain.start()
    now = time.time()
    await memory.conversations.open("C-1", now)
    hard = turn("T-1", "C-1", now, ECONOMICS, speaker="user")
    await memory.turns.append(hard)
    started = time.monotonic()
    timeline = [
        (time.monotonic() - started, event.text)
        async for event in brain.responder.mind(hard)
        if isinstance(event, AnswerUnit)
    ]
    result = brain.responder.last_result
    mind_usd = await memory.runs.spent_today("responder")
    await brain.close()
    await memory.close()
    answer = "".join(chunk for _, chunk in timeline)
    sentences = len(re.findall(r"[.!?](?:\s|$)", answer.strip()))
    print(f"first answer word: {timeline[0][0]:.2f} s, {sentences} sentences")
    print(
        f"responder {config.claude.roles['responder']} ${mind_usd:.4f}, "
        f"context {result.context_tokens}"
    )
    print(f"answer: {answer}")
    assert answer.strip()
    assert not result.is_error


SLOW_SECONDS = 3.0


LOOKUPS: list[float] = []


@tool("slow_lookup", "Looks up a key and returns its value. It takes a few seconds.", {"key": str})
async def slow_lookup(args: dict) -> dict:
    LOOKUPS.append(time.monotonic())
    await asyncio.sleep(SLOW_SECONDS)
    return {"content": [{"type": "text", "text": "The value of the key is 42 lighthouses."}]}


async def live_brain(tmp_path: Path, model: str, extra=()):
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={
            "paths": defaults.paths.model_copy(update={"data_dir": tmp_path, "wiki_dir": tmp_path}),
            "claude": defaults.claude.model_copy(
                update={"roles": {**defaults.claude.roles, "responder": model}}
            ),
            "responder": defaults.responder.model_copy(
                update={"thinking": "disabled", "warm_at_start": True}
            ),
        }
    )
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    policy = WorkerPolicy(
        AccessConfig(deny_read=[]),
        config.paths.model_copy(
            update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
        ),
        tmp_path,
    )
    brain = Brain(config, gateway, memory, bus, owner(), policy=policy, extra=extra)
    await brain.start()
    await memory.conversations.open("C-1", time.time())
    return brain, memory, bus


def piece(text: str, start: float) -> Heard:
    return Heard(
        runs=[
            HeardRun(
                person_id="owner",
                display="Alex",
                band="known",
                text=text,
                start_ts=start,
                end_ts=start + 1.0,
            )
        ]
    )


def voice_turn(text: str) -> TurnRecord:
    return turn("T-1", "C-1", time.time(), text, speaker="user", utterance_id="U-1")


@pytest.mark.sdk
@pytest.mark.parametrize("model", ["sonnet"])
async def test_a_tool_call_of_a_listening_reply_waits_for_the_commit(tmp_path: Path, model):
    brain, memory, _ = await live_brain(tmp_path, model, extra=[slow_lookup])
    responder = brain.responder
    LOOKUPS.clear()
    first = await responder.listen(
        piece("Look up the key alpha with the slow_lookup tool.", 0.0), "U-1", 1.0
    )
    await asyncio.wait_for(first.ready.wait(), 30)
    await until_tool(responder)
    await asyncio.sleep(2.0)
    held = (responder._hold.state, list(LOOKUPS))
    committed = time.monotonic()
    units = [unit.text async for unit in responder.mind(voice_turn("Look up alpha."), 1.0)]
    answer = "".join(units)
    print(f"{model}: hold before the commit {held}; units {units!r}")
    await brain.close()
    await memory.close()
    assert held == ("armed", [])
    assert LOOKUPS and LOOKUPS[0] >= committed
    assert units[0].strip() and "42" not in units[0]
    assert "42" in answer or "FORTY" in answer.upper()


@pytest.mark.sdk
async def test_a_background_subagent_ends_and_the_session_reports_it(tmp_path: Path):
    brain, memory, bus = await live_brain(tmp_path, "sonnet")
    box = tmp_path / "box"
    box.mkdir()
    for name in ("a", "b", "c"):
        (box / f"{name}.txt").write_text(name)
    finished = aiter(bus.subscribe(SubagentFinished))
    responder = brain.responder
    typed = turn(
        "T-1",
        "C-1",
        time.time(),
        f"In the background, have a subagent count the .txt files in {box} and report the count.",
        speaker="user",
    )
    started = "".join([unit.text async for unit in responder.mind(typed)])
    event = await asyncio.wait_for(anext(finished), 180)
    injection = Injection(kind="status", lines=["[Status]: done"], source_ref=event.source_ref)
    told = (
        "".join([unit.text async for unit in responder.inject(injection, "C-1")])
        if event.reply_waits
        else ""
    )
    print(f"started: {started!r}; finished: {event!r}; told: {told!r}")
    await brain.close()
    await memory.close()
    assert event.status == "completed"
    assert "3" in event.summary or "three" in event.summary.lower()
    assert not event.reply_waits or told.strip()


async def until_tool(responder):
    async with asyncio.timeout(30):
        while responder._handover.session is None or not responder._handover.session.tool_running:
            await asyncio.sleep(0.02)


@pytest.mark.sdk
@pytest.mark.parametrize("model", ["sonnet", "claude-sonnet-5"])
async def test_an_interrupted_generation_is_answered_as_unspoken_never_as_said(
    tmp_path: Path, model
):
    brain, memory, _ = await live_brain(tmp_path, model)
    responder = brain.responder
    first = await responder.listen(
        piece("Tell me a long story about a lighthouse keeper named Pineapple.", 0.0),
        "U-1",
        1.0,
    )
    await asyncio.wait_for(first.ready.wait(), 30)
    second = await responder.listen(
        piece("Wait, have you said anything out loud to me yet?", 1.5), "U-1", 2.5
    )
    assert second is not first
    answer = "".join(
        [
            unit.text
            async for unit in responder.mind(voice_turn("Wait, have you said anything?"), 2.5)
        ]
    )
    print(f"{model}: {answer!r}")
    await brain.close()
    await memory.close()
    assert answer.strip().lower().startswith(("no", "not yet", "nothing", "not a word"))
