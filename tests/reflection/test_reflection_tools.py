import asyncio

import pytest

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.task_admission import TaskAdmission
from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_tools import TaskTools
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.reflection.reflection_tools import ReflectionTools
from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import TaskRouting
from jarvis.reflection.thought_queue import ThoughtQueue
from tests.memory.samples import turn
from tests.reflection.fakes import NOW, FakeTasks, FakeThoughtStore, FakeTurns, record


def smith_turns() -> FakeTurns:
    """Returns a typed user turn and the assistant turn that answers it."""
    return FakeTurns(
        turn("T-0", "C-1", 990.0, "Who wrote the Smith paper?", speaker="user", channel="text"),
        turn("T-1", "C-1", 1_000.0, "Smith wrote it.", speaker="assistant"),
    )


@pytest.fixture
async def setup(base_config: JarvisConfig, tmp_path):
    tasks = FakeTasks()
    store = FakeThoughtStore()
    queue = ThoughtQueue(store, EventBus(asyncio.get_running_loop()))
    routing = TaskRouting(tasks, RoomLog())
    recalled = []

    async def recall(query, since, until):
        recalled.append((query, since, until))
        return "[Memory]: found"

    clock = [NOW]
    turns = smith_turns()
    holder: list[ReflectionTools] = []

    async def origin() -> TaskOrigin:
        return await holder[0].origin()

    task_tools = TaskTools(
        tasks,
        TaskAdmission(root=tmp_path, trusted=[], auto=True),
        OwnerTurn(turns, None),
        origin,
        "reflection",
        owner_label="Denis",
    )
    tools = ReflectionTools(
        base_config.reflection,
        queue,
        tasks,
        routing,
        turns,
        task_tools,
        recall,
        clock=lambda: clock[0],
    )
    holder.append(tools)
    tools.begin("C-1", "T-1")
    return tools, tasks, store, queue, routing, recalled, clock, turns, tmp_path


async def call(tools: ReflectionTools, name: str, args: dict) -> str:
    handler = next(t.handler for t in tools.tools if t.name == name)
    return (await handler(args))["content"][0]["text"]


async def test_the_tool_names(setup):
    tools = setup[0]
    assert tools.names == [
        "pass_thought",
        "start_task",
        "task_result",
        "message_task",
        "cancel_task",
        "relaunch_task",
        "tasks",
        "subscribe",
        "recall_deep",
    ]


async def test_a_second_thought_with_grounds_is_stored_and_queued(setup):
    tools, _, store, queue, *_ = setup
    reply = await call(
        tools,
        "pass_thought",
        {"level": "second", "text": "It is from 2019.", "grounds": "the wiki page, line 3"},
    )
    [thought] = tools.passed
    assert reply == f"Passed as {thought.thought_id}."
    assert thought.thought_id.startswith("R-") and thought.fate == "queued"
    assert (thought.conversation_id, thought.as_of_turn_id) == ("C-1", "T-1")
    assert store.added == [thought] and queue.queued == [thought]


async def test_a_second_thought_needs_grounds(setup):
    tools, _, store, *_ = setup
    reply = await call(tools, "pass_thought", {"level": "second", "text": "It is from 2019."})
    assert "grounds" in reply
    assert tools.passed == [] and store.added == []


async def test_a_background_thought_keeps_no_grounds(setup):
    tools, *_ = setup
    await call(tools, "pass_thought", {"level": "background", "text": "x", "grounds": "y"})
    assert tools.passed[0].grounds is None


async def test_begin_starts_a_pass_with_its_thoughts_cleared(setup):
    tools, *_ = setup
    await call(tools, "pass_thought", {"level": "background", "text": "a"})
    assert [thought.text for thought in tools.passed] == ["a"]
    tools.begin("C-1", "T-2")
    assert tools.passed == []


async def test_tasks_reads_the_port(setup):
    tools, tasks, *_ = setup
    tasks.records += [record("K-1", "running"), record("K-2", "done")]
    assert "K-1 |" in await call(tools, "tasks", {})


async def test_subscribe_routes_a_running_task(setup):
    tools, tasks, _, _, routing, *_ = setup
    tasks.records += [record("K-1", "running"), record("K-2", "done")]
    assert "start a pass" in await call(tools, "subscribe", {"task_id": "K-1"})
    assert "task_result" in await call(tools, "subscribe", {"task_id": "K-2"})
    assert "subscribed" in routing.tally(NOW)[0]


async def test_recall_deep_passes_its_arguments(setup):
    tools, _, _, _, _, recalled, *_ = setup
    assert await call(tools, "recall_deep", {"query": "Smith", "since": "2026-11-01"}) == (
        "[Memory]: found"
    )
    assert recalled == [("Smith", "2026-11-01", None)]
