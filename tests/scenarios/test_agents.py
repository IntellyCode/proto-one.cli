"""The agents System 1 starts: their questions, the messages that wake them and the core limit."""

import asyncio
import re
from pathlib import Path

from tests.rig.fake_client import FakeClient
from tests.rig.steps import say, silent, use, wait, write

QUESTION = "Delete the old draft?"


def asking(answer: str | None = "keep it"):
    """A mind that starts the scout and, with an `answer`, gives it to the scout's question."""

    def mind(query):
        if "start the scout" in query.prompt:
            yield use("agent_start", task="tidy the folder", title="Tidy", name="scout")
            yield say("Started.")
        elif "asks (blocking" in query.prompt and answer is not None:
            question = re.search(r"question id (\w+)", query.prompt).group(1)
            yield use("agent_answer", agent="scout", question_id=question, answer=answer)
            yield silent()
        elif "finished:" in query.prompt:
            yield say("The scout is back.")
        else:
            yield silent()

    return mind


def scout(query):
    """An agent that asks a blocking question and reports once it holds the answer."""
    if "Answer to your question" in query.prompt:
        yield write("The draft stays.")
    else:
        yield ("tool", "escalate", {"question": QUESTION, "blocking": True, "default": "keep"})
        yield write("I end my turn here.")


def told(rig, line: str) -> list:
    """The queries whose message carried `line` to System 1."""
    return [query for query in rig.claude.asked() if line in query.prompt]


def agent_prompts(rig) -> list[str]:
    """The messages the agents received, in order."""
    return [query.prompt for query in rig.claude.queries if query.kind == "agent"]


def results(rig, name: str) -> list[tuple]:
    """The text and failure of each call of the tool `name`."""
    return [(text, failed) for _, tool, _, text, failed in rig.claude.results if tool == name]


async def test_a_blocking_question_is_answered_by_a_message_and_each_is_told_once(rig):
    rig.claude.mind = asking()
    rig.claude.agent = scout
    async with rig.run() as j:
        j.say("start the scout.")
        await j.until(lambda: "back." in j.heard)
        await j.quiet()
        await j.silence(1.0)
    [first, answer] = agent_prompts(rig)
    assert answer == f"[Jarvis] Answer to your question {QUESTION!r}: keep it"
    assert "end your turn" in results(rig, "escalate")[0][0].lower()
    assert len(told(rig, "asks (blocking")) == 1
    assert len(told(rig, "[Agent scout]: finished: The draft stays.")) == 1
    assert not told(rig, "I end my turn here.")


async def test_a_question_open_over_a_restart_is_answered_and_wakes_the_agent(rig):
    rig.claude.mind = asking(answer=None)
    rig.claude.agent = scout
    async with rig.run() as j:
        j.say("start the scout.")
        await j.until(lambda: told(rig, "asks (blocking"))
        await j.quiet()
    [question] = re.findall(r"question id (\w+)", told(rig, "asks (blocking")[0].prompt)

    def mind(query):
        if "keep the draft" in query.prompt:
            yield use("agent_answer", agent="scout", question_id=question, answer="keep it")
            yield say("Told.")
        elif "finished:" in query.prompt:
            yield say("The scout is back.")
        else:
            yield silent()

    rig.claude.mind = mind
    async with rig.run() as j:
        j.say("keep the draft.")
        await j.until(lambda: "back." in j.heard)
        await j.quiet()
    assert len(agent_prompts(rig)) == 2
    assert len(told(rig, "[Agent scout]: finished: The draft stays.")) == 1


def messaging(query):
    """A mind that starts agents and writes to them as it is told."""
    if "start the scout" in query.prompt:
        yield use("agent_start", task="count the files", title="Count", name="scout")
        yield say("Started.")
    elif "start the clerk" in query.prompt:
        yield use("agent_start", task="count the folders", title="Folders", name="clerk")
        yield say("Running.")
    elif "ask it again" in query.prompt:
        yield use("agent_message", agent="scout", text="once more")
        yield say("Asked.")
    elif "send two" in query.prompt:
        yield use("agent_message", agent="scout", text="first thing")
        yield use("agent_message", agent="scout", text="second thing")
        yield say("Sent.")
    elif "finished:" in query.prompt:
        yield say("The scout is back.")
    else:
        yield silent()


async def reported(j, rig):
    """Starts the scout and waits until System 1 has told its report."""
    j.say("start the scout.")
    await j.until(lambda: "back." in j.heard)
    await j.quiet()


async def test_a_message_wakes_a_finished_agent(rig):
    rig.claude.mind = messaging
    rig.claude.agent = lambda query: [write("Done.")]
    async with rig.run() as j:
        await reported(j, rig)
        j.say("ask it again.", after=0.3)
        await j.until(lambda: j.heard.count("back.") == 2)
    assert agent_prompts(rig)[1:] == ["[Jarvis] once more"]


async def test_two_messages_arrive_in_order(rig):
    release = asyncio.Event()

    def agent(query):
        if "Begin" not in query.prompt:
            yield wait(release)
        yield write("Done.")

    rig.claude.mind = messaging
    rig.claude.agent = agent
    async with rig.run() as j:
        await reported(j, rig)
        j.say("send two.", after=0.3)
        await j.until(lambda: len(agent_prompts(rig)) == 3)
        release.set()
    assert agent_prompts(rig)[1:] == ["[Jarvis] first thing", "[Jarvis] second thing"]


async def test_a_message_with_every_core_running_is_refused(rig):
    release = asyncio.Event()

    def agent(query):
        if "count the folders" in Path(query.client.options.system_prompt["path"]).read_text():
            yield wait(release)
        yield write("Done.")

    rig.set(agents={"max_running": 1})
    rig.claude.mind = messaging
    rig.claude.agent = agent
    async with rig.run() as j:
        await reported(j, rig)
        j.say("start the clerk.", after=0.3)
        await j.until(lambda: "Running." in j.heard)
        await j.quiet()
        j.say("ask it again.", after=0.3)
        await j.until(lambda: "Asked." in j.heard)
        release.set()
    assert results(rig, "agent_message") == [("1 of 1 agents run; wait or stop one", True)]
    assert len(agent_prompts(rig)) == 2


async def test_an_answer_given_while_the_agents_process_closes_reaches_it(rig, monkeypatch):
    closing, answered = asyncio.Event(), asyncio.Event()
    disconnect = FakeClient.disconnect

    async def slow_disconnect(client):
        if client.kind == "agent" and not closing.is_set():
            closing.set()
            await answered.wait()
        await disconnect(client)

    monkeypatch.setattr(FakeClient, "disconnect", slow_disconnect)
    answering = asking()

    def mind(query):
        if "asks (blocking" not in query.prompt:
            yield from answering(query)
            return
        yield wait(closing)
        yield from answering(query)
        answered.set()

    rig.claude.mind = mind
    rig.claude.agent = scout
    async with rig.run() as j:
        j.say("start the scout.")
        await j.until(lambda: "back." in j.heard)
        await j.quiet()
    assert agent_prompts(rig)[1:] == [f"[Jarvis] Answer to your question {QUESTION!r}: keep it"]
    assert len(told(rig, "[Agent scout]: finished: The draft stays.")) == 1
