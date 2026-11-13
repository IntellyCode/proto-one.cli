from typing import Any

from jarvis.contracts import Intention
from jarvis.intentions.intention_store import IntentionStore
from jarvis.intentions.intention_tools import IntentionTools
from jarvis.memory.database import Database

DUE = 1_763_146_200.0


def parse(text: str) -> float:
    """Returns the time of the one readable date."""
    if text == "2026-11-14T09:30":
        return DUE
    raise ValueError(text)


def time_text(ts: float) -> str:
    """Returns `ts` as a bracketed number."""
    return f"<{ts:.0f}>"


def make_tools(store: IntentionStore) -> IntentionTools:
    return IntentionTools(
        store, lambda: ("C-1", "T-4"), parse, time_text, lambda: 5_000.0
    )


def by_name(tools: IntentionTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_hold_with_a_time_reads_back_the_time(database: Database):
    store = IntentionStore(database)
    tools = make_tools(store)
    result = await by_name(tools, "hold_intention").handler(
        {"text": "call Alex about the lease", "at": "2026-11-14T09:30"}
    )
    [held] = await store.open()
    assert text_of(result) == (
        f"Held as {held.intention_id}: call Alex about the lease; at <{DUE:.0f}>."
    )
    assert (held.trigger, held.due_ts, held.cue, held.turn_id) == (
        "clock",
        DUE,
        None,
        "T-4",
    )


async def test_hold_without_time_or_cue_asks_when(database: Database):
    store = IntentionStore(database)
    tools = make_tools(store)
    result = await by_name(tools, "hold_intention").handler({"text": "call Alex"})
    assert text_of(result) == "Say when: a time, a topic, or both."
    assert await store.open() == []


async def test_an_unreadable_time_says_so(database: Database):
    store = IntentionStore(database)
    tools = make_tools(store)
    result = await by_name(tools, "hold_intention").handler(
        {"text": "call Alex", "at": "tomorrow noon"}
    )
    assert text_of(result) == (
        "tomorrow noon is not a time I can read; give it as 2026-11-14T09:30."
    )
    assert await store.open() == []


async def test_list_and_drop(database: Database):
    store = IntentionStore(database)
    tools = make_tools(store)
    listed = await by_name(tools, "list_intentions").handler({})
    assert text_of(listed) == "You hold nothing for later."
    await by_name(tools, "hold_intention").handler(
        {"text": "ask about the draft", "cue": "the grant comes up"}
    )
    [held] = await store.open()
    listed = await by_name(tools, "list_intentions").handler({})
    assert text_of(listed) == (
        f"{held.intention_id} | ask about the draft | when the grant comes up"
    )
    dropped = await by_name(tools, "drop_intention").handler(
        {"intention_id": held.intention_id}
    )
    assert text_of(dropped) == f"Dropped {held.intention_id}."
    dropped = await by_name(tools, "drop_intention").handler(
        {"intention_id": held.intention_id}
    )
    assert text_of(dropped) == f"No open intention {held.intention_id}."


async def test_a_night_question_lists_as_tonight(database: Database):
    store = IntentionStore(database)
    await store.add(
        Intention(
            intention_id="I-1",
            kind="night",
            text="is the lease fair?",
            trigger="night",
            due_ts=None,
            cue=None,
            status="open",
            created_ts=1.0,
        )
    )
    listed = await by_name(make_tools(store), "list_intentions").handler({})
    assert text_of(listed) == "I-1 | is the lease fair? | tonight"


async def test_list_shows_a_curiosity_intention_while_reading(database: Database):
    store = IntentionStore(database)
    await store.add(
        Intention(
            intention_id="I-1",
            kind="curiosity",
            text="quantum error correction",
            trigger="curiosity",
            due_ts=None,
            cue=None,
            status="open",
            created_ts=1.0,
        )
    )
    listed = await by_name(make_tools(store), "list_intentions").handler({})
    assert text_of(listed) == "I-1 | quantum error correction | while you read on your own"


async def test_a_past_time_asks_for_one_to_come(database: Database):
    store = IntentionStore(database)
    tools = IntentionTools(
        store, lambda: ("C-1", "T-4"), parse, time_text, lambda: DUE + 1.0
    )
    result = await by_name(tools, "hold_intention").handler(
        {"text": "call Alex", "at": "2026-11-14T09:30"}
    )
    assert text_of(result) == "2026-11-14T09:30 has passed; give a time still to come."
    assert await store.open() == []
