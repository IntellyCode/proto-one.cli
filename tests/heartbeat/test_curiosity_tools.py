from pathlib import Path
from typing import Any

from jarvis.heartbeat.curiosity_tools import OWNER_ONLY, CuriosityTools
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
from jarvis.heartbeat.reading_switch import ReadingSwitch
from jarvis.heartbeat.steers import Steers
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore
from tests.turns.fakes import RecordingBus

NOW = 5_000.0


class Clock:
    """A clock whose time a test sets."""

    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        """Returns the time the test set."""
        return self.now


def make_tools(
    database: Database, root: Path, owner: bool = True, clock: Clock | None = None
) -> tuple[CuriosityTools, ReadingSwitch, IntentionStore, Steers]:
    store = IntentionStore(database)
    switch = ReadingSwitch(RecordingBus())
    now = Clock() if clock is None else clock
    steers = Steers(store, KvStore(database), 3.0, 3, clock=now)

    async def allowed() -> bool:
        return owner

    tools = CuriosityTools(store, switch, steers, root, allowed, lambda: ("C-1", "T-4"), now)
    return tools, switch, store, steers


def outcome(on_subject: bool) -> HeartbeatOutcome:
    """Returns a quiet read outcome judged on the idea."""
    return HeartbeatOutcome(
        outcome="quiet",
        summary="The page was read.",
        question=None,
        worth_saying=False,
        importance=5,
        instruction=None,
        gist=None,
        grade=None,
        appraisal=None,
        on_subject=on_subject,
    )


def by_name(tools: CuriosityTools, name: str):
    return next(definition for definition in tools.tools if definition.name == name)


def text_of(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


def test_every_curiosity_tool_names_the_heartbeat(database: Database, tmp_path: Path):
    tools, _, _, _ = make_tools(database, tmp_path)
    for name in ("direct_curiosity", "pause_reading", "curiosity_state"):
        assert "the heartbeat" in by_name(tools, name).description


async def test_direct_curiosity_stores_an_open_curiosity_intention(
    database: Database, tmp_path: Path
):
    tools, _, store, _ = make_tools(database, tmp_path)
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
    assert "leans toward quantum error correction" in text_of(result)


async def test_direct_curiosity_names_every_standing_idea(database: Database, tmp_path: Path):
    clock = Clock()
    tools, _, _, _ = make_tools(database, tmp_path, clock=clock)
    await by_name(tools, "direct_curiosity").handler({"subject": "urn models"})
    clock.now += 0.1
    result = await by_name(tools, "direct_curiosity").handler({"subject": "robust control"})
    assert "robust control; urn models" in text_of(result)


async def test_a_folder_subject_inside_the_root_is_stored(database: Database, tmp_path: Path):
    folder = tmp_path / "notes"
    folder.mkdir()
    tools, _, store, _ = make_tools(database, tmp_path)
    await by_name(tools, "direct_curiosity").handler({"subject": str(folder)})
    [held] = await store.open()
    assert held.text == str(folder)


async def test_a_folder_subject_outside_the_root_is_refused(database: Database, tmp_path: Path):
    tools, _, store, _ = make_tools(database, tmp_path)
    result = await by_name(tools, "direct_curiosity").handler({"subject": "/etc"})
    assert await store.open() == []
    assert text_of(result) == (
        f"/etc is no folder inside {tmp_path}; name a folder inside it, or a topic."
    )


async def test_curiosity_state_with_nothing_steered_says_the_reading_ranges_freely(
    database: Database, tmp_path: Path
):
    tools, _, _, _ = make_tools(database, tmp_path)
    result = await by_name(tools, "curiosity_state").handler({})
    assert text_of(result).startswith("Your reading ranges freely")


async def test_curiosity_state_lists_a_standing_idea_with_its_reads(
    database: Database, tmp_path: Path
):
    tools, _, store, steers = make_tools(database, tmp_path)
    await by_name(tools, "direct_curiosity").handler({"subject": "urn models"})
    [held] = await store.open()
    await steers.record(held.intention_id, Path("books/a.md"), outcome(True))
    text = text_of(await by_name(tools, "curiosity_state").handler({}))
    assert "Standing:" in text
    assert held.intention_id in text
    assert "strength 1.00" in text
    assert "1 reads, 1 on the idea" in text
    assert "latest: books/a.md" in text


async def test_curiosity_state_counts_every_read_past_the_kept_twenty(
    database: Database, tmp_path: Path
):
    tools, _, store, steers = make_tools(database, tmp_path)
    await by_name(tools, "direct_curiosity").handler({"subject": "urn models"})
    [held] = await store.open()
    for index in range(22):
        await steers.record(held.intention_id, Path(f"books/{index}.md"), outcome(True))
    text = text_of(await by_name(tools, "curiosity_state").handler({}))
    assert "22 reads, 22 on the idea" in text


async def test_curiosity_state_names_why_an_idea_closed(database: Database, tmp_path: Path):
    tools, _, store, _ = make_tools(database, tmp_path)
    await by_name(tools, "direct_curiosity").handler({"subject": "urn models"})
    [held] = await store.open()
    await store.close(held.intention_id, "dropped", NOW)
    text = text_of(await by_name(tools, "curiosity_state").handler({}))
    assert "Closed in the last two weeks:" in text
    assert "it was dropped" in text


async def test_curiosity_state_is_read_only(database: Database, tmp_path: Path):
    tools, _, _, _ = make_tools(database, tmp_path)
    assert by_name(tools, "curiosity_state").annotations.read_only_hint is True


async def test_pause_reading_from_the_owner_sets_the_switch(database: Database, tmp_path: Path):
    tools, switch, _, _ = make_tools(database, tmp_path, owner=True)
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
    tools, switch, _, _ = make_tools(database, tmp_path, owner=False)
    result = await by_name(tools, "pause_reading").handler({"on": True})
    assert text_of(result) == OWNER_ONLY
    assert switch.paused is False
