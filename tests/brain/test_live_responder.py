import asyncio
import json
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
    ExchangeRecorded,
    Heard,
    HeardRun,
    ToolAnswered,
    ToolCalled,
    TurnRecord,
)
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.brain.conftest import no_held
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
    memory = MemoryStore(config)
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    policy = WorkerPolicy(
        AccessConfig(deny_read=[]),
        config.paths.model_copy(
            update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
        ),
        tmp_path,
    )
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
    )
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
    await brain.close(False)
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
ORDER: list[str] = []


@tool("slow_lookup", "Looks up a key and returns its value. It takes a few seconds.", {"key": str})
async def slow_lookup(args: dict) -> dict:
    LOOKUPS.append(time.monotonic())
    await asyncio.sleep(SLOW_SECONDS)
    ORDER.append("lookup returned")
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
    memory = MemoryStore(config)
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    policy = WorkerPolicy(
        AccessConfig(deny_read=[]),
        config.paths.model_copy(
            update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
        ),
        tmp_path,
    )
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
        extra=extra,
    )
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
async def test_the_tool_events_follow_the_call_the_result_and_the_exchange(tmp_path: Path, model):
    brain, memory, bus = await live_brain(tmp_path, model, extra=[slow_lookup])
    ORDER.clear()
    answers: list[ToolAnswered] = []
    lookups: set[str] = set()

    async def record():
        async for event in bus.subscribe(ToolCalled, ToolAnswered, ExchangeRecorded):
            if isinstance(event, ToolCalled) and event.name == "slow_lookup":
                lookups.add(event.call_id)
            if isinstance(event, ToolCalled | ToolAnswered) and event.call_id not in lookups:
                continue
            ORDER.append(type(event).__name__)
            if isinstance(event, ToolAnswered):
                answers.append(event)

    watcher = asyncio.create_task(record())
    units = [
        unit.text
        async for unit in brain.responder.mind(
            voice_turn("Look up the key alpha with the slow_lookup tool."), 1.0
        )
    ]
    await asyncio.sleep(0.5)
    watcher.cancel()
    print(f"{model}: order {ORDER}; units {units!r}")
    await brain.close(False)
    await memory.close()
    assert ORDER.index("ToolCalled") < ORDER.index("lookup returned")
    assert ORDER.index("lookup returned") < ORDER.index("ToolAnswered")
    assert ORDER.index("ToolAnswered") < ORDER.index("ExchangeRecorded")
    assert "42 lighthouses" in answers[0].result


def transcript(brain: Brain) -> str:
    """The messages of System 1's present session, from the transcript the CLI wrote."""
    responder = brain.responder
    path = responder._files._folder() / f"{responder._handover.session.session_id}.jsonl"
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    return "\n".join(
        json.dumps(e["message"]) for e in entries if e["type"] in {"user", "assistant"}
    )


@pytest.mark.sdk
@pytest.mark.parametrize("ahead", [True, False], ids=["fork-opened-ahead", "fork-at-the-draft"])
async def test_unheard_drafts_and_dropped_words_leave_the_real_session(tmp_path: Path, ahead):
    brain, memory, _ = await live_brain(tmp_path, "sonnet")
    responder = brain.responder
    first = await responder.listen(
        piece("Tell me a story about a lighthouse keeper named Pineapple.", 0.0), "U-1", 1.0
    )
    await asyncio.wait_for(first.ready.wait(), 30)
    if ahead:
        responder.expect_more()
        await asyncio.sleep(1.0)
    started = time.monotonic()
    second = await responder.listen(
        piece("Actually, only tell me what two plus two is.", 1.5), "U-1", 2.5
    )
    await asyncio.wait_for(second.ready.wait(), 30)
    took = time.monotonic() - started
    units = [unit.text async for unit in responder.mind(voice_turn("What is two plus two?"), 2.5)]
    kept = transcript(brain)
    print(f"ahead={ahead} second draft ready after {took:.2f} s: {units!r}")
    assert kept.count("lighthouse keeper named Pineapple") == 1
    assert "two plus two" in kept
    assert first.gen != second.gen
    assert len(units) and "four" in "".join(units).lower().replace("4", "four")

    dropped = await responder.listen(piece("The secret word is marmalade.", 9.0), "U-2", 10.0)
    await asyncio.wait_for(dropped.ready.wait(), 30)
    responder.drop_draft()
    await responder.stopped()
    last = voice_turn("What did I ask you to compute?")
    answer = "".join([unit.text async for unit in responder.mind(last)])
    print(f"after the drop: {answer!r}")
    assert "marmalade" not in transcript(brain)
    assert "two" in answer.lower() or "2" in answer
    await brain.close(False)
    await memory.close()
