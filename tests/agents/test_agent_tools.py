import asyncio

from tests.agents.conftest import Rig
from tests.agents.fakes import HOLD, query
from tests.agents.test_agents import until


def tools(rig: Rig) -> dict:
    return {definition.name: definition for definition in rig.agents.tools}


async def call(rig: Rig, tool: str, **args) -> str:
    reply = await tools(rig)[tool].handler(args)
    return reply["content"][0]["text"]


async def test_the_nine_tools_are_served(rig: Rig):
    assert set(tools(rig)) == {
        "agent_start",
        "agent_list",
        "agent_read",
        "agent_message",
        "agent_answer",
        "agent_interrupt",
        "agent_stop",
        "agent_resume",
        "agent_delete",
    }


async def test_agent_start_describes_the_effort_guidance(rig: Rig):
    description = tools(rig)["agent_start"].description
    assert "Haiku runs at low or medium." in description
    assert "Medium fits nearly every task." in description


async def test_start_list_read_message_stop_resume_delete(rig: Rig):
    rig.gateway.script([HOLD, *query("one")], query("two"))
    reply = await call(rig, "agent_start", task="Research tea", name="tea", model="opus")
    assert reply.startswith("Agent tea (") and "runs on opus" in reply
    assert "tea" in await call(rig, "agent_list")
    assert await call(rig, "agent_message", agent="tea", text="hurry") == "Sent."
    rig.gateway.sessions[0].release()
    record = rig.agents.snapshot()[0]
    await until(lambda: record.status == "idle")
    read = await call(rig, "agent_read", agent="tea", count=3)
    assert "Report: two" in read and "message from jarvis: hurry" in read
    assert await call(rig, "agent_stop", agent="tea") == "Stopped."
    rig.gateway.script(query("three"))
    assert await call(rig, "agent_resume", agent="tea", text="go on") == "Resumed."
    await until(lambda: record.report == "three")
    assert await call(rig, "agent_delete", agent=record.short_id) == "Deleted."
    assert await call(rig, "agent_list") == "No agents."


async def test_read_shows_open_questions_and_answer_closes_them(rig: Rig):
    rig.gateway.script([HOLD])
    await call(rig, "agent_start", task="Task", name="tea")
    record = rig.agents.snapshot()[0]
    waiting = asyncio.create_task(rig.agents.ask(record.agent_id, "Delete it?", True, "keep"))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    read = await call(rig, "agent_read", agent="tea")
    question_id = record.questions[0].question_id
    assert f"Question {question_id} (blocking): Delete it? Default: keep" in read
    assert await call(rig, "agent_answer", agent="tea", question_id=question_id, answer="no") == (
        "Answered."
    )
    assert await waiting == "Answer: no"
    assert "Question" not in await call(rig, "agent_read", agent="tea")


async def test_a_refusal_answers_as_the_tool_reply(rig: Rig):
    assert await call(rig, "agent_stop", agent="ghost") == "'ghost' names 0 agents"
    assert "Haiku runs at low or medium" in await call(
        rig, "agent_start", task="T", model="haiku", effort="high"
    )


async def test_a_failed_start_names_the_reason(rig: Rig):
    reply = await call(rig, "agent_start", task="Task")
    assert "failed to start" in reply and "did not open" in reply
