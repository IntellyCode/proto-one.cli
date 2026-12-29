import asyncio

from tests.agents.conftest import Rig
from tests.agents.fakes import FOLD, HOLD, query
from tests.agents.test_agents import until
from tests.fakes.served import served


def tools(rig: Rig) -> dict:
    return {definition.name: definition for definition in served(rig.agents.tools)}


async def call(rig: Rig, tool: str, **args) -> str:
    reply = await tools(rig)[tool].handler(args)
    return reply["content"][0]["text"]


async def test_the_eight_tools_are_served(rig: Rig):
    assert set(tools(rig)) == {
        "agent_start",
        "agent_list",
        "agent_read",
        "agent_message",
        "agent_answer",
        "agent_interrupt",
        "agent_stop",
        "agent_delete",
    }


async def test_agent_start_takes_a_task_a_title_and_a_name(rig: Rig):
    properties = tools(rig)["agent_start"].input_schema["properties"]
    assert set(properties) == {"task", "title", "name"}
    assert tools(rig)["agent_start"].input_schema["required"] == ["task", "title"]


async def test_start_list_read_message_stop_wake_delete(rig: Rig):
    rig.gateway.script([HOLD, *query("one")], query("two"))
    reply = await call(rig, "agent_start", task="Research tea", title="Tea prices", name="tea")
    record_id = rig.agents.snapshot()[0].agent_id
    await until(lambda: rig.gateway.sessions)
    assert reply == f"Core 1 (id {record_id}) runs: Tea prices"
    assert "Core 1 · Tea prices · " in await call(rig, "agent_list")
    assert await call(rig, "agent_message", agent="tea", text="hurry") == "Sent."
    rig.gateway.sessions[0].release()
    record = rig.agents.snapshot()[0]
    await until(lambda: record.status == "idle")
    read = await call(rig, "agent_read", agent="tea", count=3)
    assert "Report: two" in read and "message from jarvis: hurry" in read
    assert await call(rig, "agent_stop", agent="tea") == "Stopped."
    rig.gateway.script(query("three"))
    assert await call(rig, "agent_message", agent="tea", text="go on") == "Sent."
    await until(lambda: record.report == "three")
    assert await call(rig, "agent_delete", agent=record.short_id) == "Deleted."
    assert await call(rig, "agent_list") == "No agents."


async def test_read_shows_open_questions_and_answer_closes_them(rig: Rig):
    rig.gateway.script([HOLD], FOLD)
    await call(rig, "agent_start", task="Task", title="A task", name="tea")
    record = rig.agents.snapshot()[0]
    await until(lambda: record.status == "running")
    for _ in range(5):
        await asyncio.sleep(0)
    await rig.agents.ask(record.agent_id, "Delete it?", True, "keep")
    read = await call(rig, "agent_read", agent="tea")
    question_id = record.questions[0].question_id
    assert f"Question {question_id} (blocking): Delete it? Default: keep" in read
    assert await call(rig, "agent_answer", agent="tea", question_id=question_id, answer="no") == (
        "Answered."
    )
    await until(lambda: record.questions[0].answer == "no")
    assert "Question" not in await call(rig, "agent_read", agent="tea")


async def test_a_refusal_answers_as_the_tool_reply(rig: Rig):
    assert await call(rig, "agent_stop", agent="ghost") == "'ghost' names 0 agents"


async def test_a_start_answers_at_once_and_a_session_that_does_not_open_fails_it(rig: Rig):
    assert "runs: A task" in await call(rig, "agent_start", task="Task", title="A task")
    record = rig.agents.snapshot()[0]
    await until(lambda: record.status == "failed")
    assert "did not open" in await call(rig, "agent_read", agent="task")


async def test_list_shows_cores_and_recent_agents_and_every_tool_takes_a_core(rig: Rig):
    rig.gateway.script(query("one"))
    rig.gateway.script([HOLD])
    old = rig.agents.snapshot()
    await call(rig, "agent_start", task="Old task", title="Old title", name="old")
    record = rig.agents.snapshot()[0]
    await until(lambda: record.status == "idle")
    await call(rig, "agent_start", task="New task", title="New title", name="new")
    assert not old
    listed = (await call(rig, "agent_list")).split("\n")
    assert any(line.startswith("Core 2 · New title · ") for line in listed[:2])
    assert "Core 1 · Old title · idle · Old task" in "\n".join(listed)
    assert await call(rig, "agent_message", agent="Core 2", text="hi") == "Sent."
    record.ended_ts -= 10_000
    listed = await call(rig, "agent_list")
    assert "recent · Old title · finished 2h" in listed and "Core 1" not in listed
    assert "Report: one" in await call(rig, "agent_read", agent="old")
