import pytest

from jarvis.brain.record_tools import RecordTools
from jarvis.memory import MemoryStore
from tests.fakes.served import served
from tests.memory.samples import turn


def text_of(result: dict) -> str:
    return result["content"][0]["text"]


@pytest.fixture
async def rig(memory: MemoryStore):
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(turn("T-1", "C-1", 1_000.0, "Remember this.", speaker="user"))
    await memory.turns.append(turn("T-2", "C-1", 1_002.0, "Noted.", speaker="assistant"))
    await memory.turns.append(turn("T-3", "C-1", 1_004.0, "Off the record.", speaker="user"))
    answering = {"turn": "T-3"}
    tools = RecordTools(memory.turns, lambda: ("C-1", answering["turn"]))
    return served(tools.tools)[0], memory, answering


async def test_going_off_the_record_marks_the_asking_turn_and_every_later_turn(rig):
    off_record, memory, _ = rig
    result = await off_record.handler({"on": True})
    assert text_of(result).startswith("Off the record until the owner asks")
    await memory.turns.append(turn("T-4", "C-1", 1_006.0, "A secret.", speaker="user"))
    await memory.turns.append(turn("T-5", "C-1", 1_008.0, "Kept.", speaker="assistant"))
    marked = {t.turn_id: t.off_record for t in await memory.turns.conversation("C-1")}
    assert marked == {"T-1": False, "T-2": False, "T-3": True, "T-4": True, "T-5": True}
    assert await off_record.handler({"on": True}) == {
        "content": [{"type": "text", "text": "Already off the record."}]
    }


async def test_earlier_takes_the_two_turns_before_the_asking_turn(rig):
    off_record, memory, _ = rig
    result = await off_record.handler({"on": True, "earlier": True})
    assert "with the turn before this one" in text_of(result)
    marked = {t.turn_id: t.off_record for t in await memory.turns.conversation("C-1")}
    assert marked == {"T-1": True, "T-2": True, "T-3": True}


async def test_going_back_on_the_record_ends_the_span(rig):
    off_record, memory, _ = rig
    await off_record.handler({"on": True})
    assert text_of(await off_record.handler({"on": False})) == "Back on the record."
    await memory.turns.append(turn("T-4", "C-1", 1_006.0, "Public again.", speaker="user"))
    assert (await memory.turns.get("T-4")).off_record is False
    assert text_of(await off_record.handler({"on": False})) == "Already on the record."


async def test_the_span_ends_with_the_conversation(rig):
    off_record, memory, _ = rig
    await off_record.handler({"on": True})
    await memory.conversations.open("C-2", 2_000.0)
    await memory.turns.append(turn("T-9", "C-2", 2_000.0, "A new day.", speaker="user"))
    assert (await memory.turns.get("T-9")).off_record is False
