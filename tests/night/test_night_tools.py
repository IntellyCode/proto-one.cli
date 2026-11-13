from typing import Any

from jarvis.contracts import Briefing
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from jarvis.night.briefing_store import BriefingStore
from jarvis.night.night_tools import NightTools


def make_tools(database: Database) -> NightTools:
    return NightTools(
        IntentionStore(database),
        BriefingStore(database),
        lambda: ("C-1", "T-4"),
        lambda: 5_000.0,
    )


def by_name(tools: NightTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_sleep_on_holds_the_question_for_tonight(database: Database):
    store = IntentionStore(database)
    tools = NightTools(store, BriefingStore(database), lambda: ("C-1", "T-4"), lambda: 5_000.0)
    result = await by_name(tools, "sleep_on").handler({"question": "is the lease fair?"})
    [held] = await store.night()
    assert text_of(result) == f"Held {held.intention_id} for tonight: is the lease fair?"
    assert (held.kind, held.trigger, held.status, held.turn_id) == (
        "night",
        "night",
        "open",
        "T-4",
    )
    assert (held.due_ts, held.cue) == (None, None)


async def test_briefing_returns_the_latest_text_and_marks_it_read(database: Database):
    briefings = BriefingStore(database)
    await briefings.put(Briefing(day="2026-11-13", text="first night", created_ts=1.0))
    await briefings.put(Briefing(day="2026-11-14", text="second night", created_ts=2.0))
    tools = NightTools(
        IntentionStore(database), briefings, lambda: ("C-1", None), lambda: 5_000.0
    )
    result = await by_name(tools, "briefing").handler({})
    assert text_of(result) == "second night"
    assert (await briefings.get("2026-11-14")).read_ts == 5_000.0


async def test_briefing_without_one_says_so(database: Database):
    result = await by_name(make_tools(database), "briefing").handler({})
    assert text_of(result) == "No briefing yet; the next one comes after the quiet hours."
