import asyncio

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.reflection.reflection_tools import ReflectionTools
from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import TaskRouting
from jarvis.reflection.thought_queue import ThoughtQueue
from tests.reflection.fakes import NOW, FakeTasks, FakeThoughtStore, record


@pytest.fixture
async def setup(base_config: JarvisConfig):
    tasks = FakeTasks()
    store = FakeThoughtStore()
    queue = ThoughtQueue(store, EventBus(asyncio.get_running_loop()))
    routing = TaskRouting(tasks, RoomLog())
    recalled = []

    async def recall(query, since, until):
        recalled.append((query, since, until))
        return "[Memory]: found"

    clock = [NOW]
    tools = ReflectionTools(
        base_config.reflection, queue, tasks, routing, recall, lambda: clock[0]
    )
    tools.begin("C-1", "T-1")
    return tools, tasks, store, queue, routing, recalled, clock


async def call(tools: ReflectionTools, name: str, args: dict) -> str:
    handler = next(t.handler for t in tools.tools if t.name == name)
    return (await handler(args))["content"][0]["text"]


async def test_the_tool_names(setup):
    tools = setup[0]
    assert tools.names == [
        "pass_thought",
        "start_task",
        "tasks",
        "task_result",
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


async def test_start_task_records_reflection_as_its_starter(setup):
    tools, tasks, *_ = setup
    reply = await call(
        tools, "start_task", {"question": "Who wrote it?", "effort": "low", "kind": "answer"}
    )
    [request] = tasks.submitted
    assert request.started_by == "reflection" and request.conversation_id == "C-1"
    assert reply.startswith(f"Task {request.task_id} is queued")


async def test_tasks_and_task_result_read_the_port(setup):
    tools, tasks, *_ = setup
    tasks.records += [record("K-1", "running"), record("K-2", "done")]
    assert "K-1 |" in await call(tools, "tasks", {})
    assert await call(tools, "task_result", {"task_id": "K-1"}) == "Task K-1 is running."
    result = await call(tools, "task_result", {"task_id": "K-2"})
    assert "Smith, 2019, in full." in result and "Sources: Methods/Smith2019.md" in result
    assert "No task K-9" in await call(tools, "task_result", {"task_id": "K-9"})


async def test_subscribe_routes_a_running_task(setup):
    tools, tasks, _, _, routing, *_ = setup
    tasks.records += [record("K-1", "running"), record("K-2", "done")]
    assert "start a pass" in await call(tools, "subscribe", {"task_id": "K-1"})
    assert "task_result" in await call(tools, "subscribe", {"task_id": "K-2"})
    assert "subscribed" in routing.tally(NOW)[0]


async def test_recall_deep_passes_its_arguments(setup):
    tools, *_, recalled, _ = setup
    assert await call(tools, "recall_deep", {"query": "Smith", "since": "2026-11-01"}) == (
        "[Memory]: found"
    )
    assert recalled == [("Smith", "2026-11-01", None)]
