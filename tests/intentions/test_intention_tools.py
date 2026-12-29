from typing import Any

from jarvis.contracts import Intention
from jarvis.intentions.intention_store import IntentionStore
from jarvis.intentions.intention_tools import IntentionTools
from jarvis.intentions.intentions import Intentions
from jarvis.memory.database import Database
from tests.fakes.served import served

DUE = 1_763_146_200.0


def parse(text: str) -> float:
    """Returns the time of the one readable date."""
    if text == "2026-11-14T09:30":
        return DUE
    raise ValueError(text)


def time_text(ts: float) -> str:
    """Returns `ts` as a bracketed number."""
    return f"<{ts:.0f}>"


def make_tools(database: Database) -> IntentionTools:
    intentions = Intentions(database, [].append, parse, None, None, clock=lambda: 5_000.0)
    return IntentionTools(
        IntentionStore(database), intentions.hold, parse, time_text, lambda: 5_000.0
    )


def by_name(tools: IntentionTools, name: str):
    return next(definition for definition in served(tools.tools) if definition.name == name)


def text_of(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_hold_with_a_time_reads_back_the_time(database: Database):
    store = IntentionStore(database)
    tools = make_tools(database)
    result = await by_name(tools, "hold_intention").handler(
        {"text": "call Alex about the lease", "at": "2026-11-14T09:30"}
    )
    [held] = await store.open()
    assert text_of(result) == (
        f"Held as {held.intention_id}: call Alex about the lease; at <{DUE:.0f}>."
    )
    assert held.due_ts == DUE


async def test_hold_without_a_time_asks_when(database: Database):
    store = IntentionStore(database)
    tools = make_tools(database)
    result = await by_name(tools, "hold_intention").handler({"text": "call Alex"})
    assert text_of(result) == "Say when: a time."
    assert await store.open() == []


async def test_list_and_drop(database: Database):
    store = IntentionStore(database)
    tools = make_tools(database)
    listed = await by_name(tools, "list_intentions").handler({})
    assert text_of(listed) == "You hold nothing for later."
    await by_name(tools, "hold_intention").handler(
        {"text": "ask about the draft", "at": "2026-11-14T09:30"}
    )
    [held] = await store.open()
    listed = await by_name(tools, "list_intentions").handler({})
    assert text_of(listed) == f"{held.intention_id} | ask about the draft | at <{DUE:.0f}>"
    dropped = await by_name(tools, "drop_intention").handler({"intention_id": held.intention_id})
    assert text_of(dropped) == f"Dropped {held.intention_id}."
    dropped = await by_name(tools, "drop_intention").handler({"intention_id": held.intention_id})
    assert text_of(dropped) == f"No open intention {held.intention_id}."


async def test_an_intention_without_a_time_lists_as_such(database: Database):
    store = IntentionStore(database)
    await store.add(
        Intention(intention_id="I-1", text="read it", due_ts=None, status="open", created_ts=1.0)
    )
    listed = await by_name(make_tools(database), "list_intentions").handler({})
    assert text_of(listed) == "I-1 | read it | no time set"
