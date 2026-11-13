from pathlib import Path
from typing import Any

from jarvis.heartbeat.curiosity_tools import OWNER_ONLY, CuriosityTools
from jarvis.heartbeat.reading_switch import ReadingSwitch
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from tests.turns.fakes import RecordingBus


def make_tools(
    database: Database, root: Path, owner: bool = True
) -> tuple[CuriosityTools, ReadingSwitch, IntentionStore]:
    store = IntentionStore(database)
    switch = ReadingSwitch(RecordingBus())

    async def allowed() -> bool:
        return owner

    tools = CuriosityTools(
        store, switch, root, allowed, lambda: ("C-1", "T-4"), lambda: 5_000.0
    )
    return tools, switch, store


def by_name(tools: CuriosityTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_direct_curiosity_stores_an_open_curiosity_intention(
    database: Database, tmp_path: Path
):
    tools, _, store = make_tools(database, tmp_path)
    result = await by_name(tools, "direct_curiosity").handler(
        {"subject": "quantum error correction"}
    )
    [held] = await store.open()
    assert (held.kind, held.trigger, held.text, held.turn_id) == (
        "curiosity",
        "curiosity",
        "quantum error correction",
        "T-4",
    )
    assert (held.due_ts, held.cue, held.status) == (None, None, "open")
    assert text_of(result) == (
        f"Held as {held.intention_id}: your own reading turns to quantum error correction "
        "until it is dropped."
    )


async def test_a_folder_subject_inside_the_root_is_stored(database: Database, tmp_path: Path):
    folder = tmp_path / "notes"
    folder.mkdir()
    tools, _, store = make_tools(database, tmp_path)
    await by_name(tools, "direct_curiosity").handler({"subject": str(folder)})
    [held] = await store.open()
    assert held.text == str(folder)


async def test_a_folder_subject_outside_the_root_is_refused(database: Database, tmp_path: Path):
    tools, _, store = make_tools(database, tmp_path)
    result = await by_name(tools, "direct_curiosity").handler({"subject": "/etc"})
    assert await store.open() == []
    assert text_of(result) == (
        f"/etc is no folder inside {tmp_path}; name a folder inside it, or a topic."
    )


async def test_pause_reading_from_the_owner_sets_the_switch(database: Database, tmp_path: Path):
    tools, switch, _ = make_tools(database, tmp_path, owner=True)
    paused = await by_name(tools, "pause_reading").handler({"on": True})
    assert switch.paused is True
    assert text_of(paused) == "Your own reading is paused until the owner asks you to read again."
    paused = await by_name(tools, "pause_reading").handler({"on": True})
    assert text_of(paused) == "Your own reading is already paused."
    resumed = await by_name(tools, "pause_reading").handler({"on": False})
    assert switch.paused is False
    assert text_of(resumed) == "Your own reading runs again."


async def test_pause_reading_from_another_voice_returns_owner_only(
    database: Database, tmp_path: Path
):
    tools, switch, _ = make_tools(database, tmp_path, owner=False)
    result = await by_name(tools, "pause_reading").handler({"on": True})
    assert text_of(result) == OWNER_ONLY
    assert switch.paused is False
