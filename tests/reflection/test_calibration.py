from types import SimpleNamespace

from jarvis.contracts import Memory
from jarvis.memory.thought_repository import StoredThought
from jarvis.reflection.calibration import Calibration, bar_line
from tests.fakes.owner import owner

CONFIG = SimpleNamespace(bar_window=30, max_cases=6, max_rules=8)


def stored(thought_id: str, fate: str, outcome=None, target=None, ts=10.0, **fields):
    return StoredThought(
        thought_id=thought_id,
        conversation_id="C-1",
        level=fields.get("level", "second"),
        text=f"thought {thought_id}",
        grounds=None,
        as_of_turn_id="T-0",
        fate=fate,
        created_ts=ts,
        fate_ts=ts,
        voiced_turn_id=f"T-{thought_id}" if fate == "voiced" else None,
        outcome=outcome,
        target=target,
    )


def memory(memory_id: str, text: str, **attrs) -> Memory:
    return Memory(
        id=memory_id,
        kind="lesson",
        text=text,
        attrs={"stage": "observation", "scope_tags": [], **attrs},
        importance=0.5,
        last_accessed_ts=0.0,
        created_ts=20.0,
        valid_from=None,
        valid_to=None,
        supersedes_id=None,
        status="active",
        source_turn_ids=[],
        scope=None,
    )


class FakeThoughts:
    """`ThoughtStore` stand-in holding thoughts newest first."""

    def __init__(self, thoughts):
        self.thoughts = thoughts

    async def recent(self, n):
        """Returns the first `n` thoughts."""
        return self.thoughts[:n]


class FakeTurns:
    """`TurnLog` stand-in holding one conversation."""

    def __init__(self, turns):
        self.turns = {turn.turn_id: turn for turn in turns}

    async def get(self, turn_id):
        """Returns the turn or None."""
        return self.turns.get(turn_id)

    async def conversation(self, conversation_id):
        """Returns every turn."""
        return list(self.turns.values())

    async def on_record(self, conversation_id):
        """Returns the turns on the record."""
        return [turn for turn in self.turns.values() if not turn.off_record]


class FakeMemories:
    """`MemoryRepository` stand-in holding memories of every kind."""

    def __init__(self, memories):
        self.memories = memories

    async def by_kind(self, kinds):
        """Returns every memory."""
        return self.memories


def turn(turn_id: str, speaker: str, text: str, off_record: bool = False):
    return SimpleNamespace(turn_id=turn_id, speaker=speaker, text=text, off_record=off_record)


def test_the_bar_line_counts_declined_and_rejected_thoughts_as_wrong():
    counted = [
        stored("1", "voiced", "welcomed"),
        stored("2", "voiced", "taken_up"),
        stored("3", "voiced", "waved_off"),
        stored("4", "voiced", "rejected"),
        stored("5", "voiced", "unclear"),
        stored("6", "declined"),
    ]
    assert bar_line(counted, 2, "Denis") == (
        "Of your last 6 thoughts, Denis welcomed or took up 2 and waved off 1 as unneeded; "
        "2 were wrong (1 rejected by Denis, 1 declined by the quick self); 1 drew no clear "
        "reaction. In the same stretch Denis corrected Jarvis 2 times where you passed nothing."
    )


async def test_the_blocks_hold_the_reflection_rules_the_bar_line_and_the_cases():
    rule = memory("M-1", "Raise only what is false.", stage="principle", scope_tags=["reflection"])
    other = memory("M-2", "Speak slowly.", stage="principle", scope_tags=["voice"])
    missed = memory("M-3", "Wrong year.", quote="It is from 2021.", target="missed")
    thoughts = [
        stored("1", "voiced", "welcomed", "content", ts=12.0),
        stored("2", "voiced", "rejected", "relevance", ts=11.0),
        stored("3", "queued", ts=10.0),
        stored("4", "voiced", None, None, ts=9.0, level="background"),
    ]
    turns = [
        turn("T-1", "assistant", "The paper is from 2019."),
        turn("T-2", "user", "Good catch."),
        turn("T-1x", "assistant", "x"),
    ]
    calibration = Calibration(
        FakeThoughts(thoughts),
        FakeTurns([turns[0], turns[1]]),
        FakeMemories([rule, other, missed]),
        CONFIG,
        owner(),
    )
    rules_part, calibration_part = await calibration.blocks()
    assert rules_part == (
        "## What Denis told you about your judgement\n- Raise only what is false."
    )
    assert calibration_part.startswith("## Your calibration\nOf your last 2 thoughts, Denis")
    assert (
        '- Good: you passed "thought 1"; Jarvis said "The paper is from 2019."; '
        'Denis answered "Good catch." (welcomed, about content).'
    ) in calibration_part
    assert '- Missed: Denis corrected Jarvis with "It is from 2021." and you passed nothing.' in (
        calibration_part
    )


async def test_max_rules_sizes_the_rules_part():
    rules = [
        memory(f"M-{n}", f"Rule {n}.", stage="principle", scope_tags=["reflection"])
        for n in range(3)
    ]
    config = SimpleNamespace(bar_window=30, max_cases=6, max_rules=2)
    calibration = Calibration(
        FakeThoughts([]), FakeTurns([]), FakeMemories(rules), config, owner()
    )
    [rules_part] = await calibration.blocks()
    assert rules_part.splitlines()[1:] == ["- Rule 0.", "- Rule 1."]


async def test_an_empty_history_yields_no_blocks():
    calibration = Calibration(
        FakeThoughts([]), FakeTurns([]), FakeMemories([]), CONFIG, owner()
    )
    assert await calibration.blocks() == []


async def test_the_next_words_leave_out_turns_off_the_record():
    thoughts = [stored("1", "voiced", "welcomed", "content", ts=12.0)]
    turns = [
        turn("T-1", "assistant", "The paper is from 2019."),
        turn("T-2", "user", "Between us, it is actually 2021.", off_record=True),
        turn("T-3", "user", "Good catch."),
    ]
    calibration = Calibration(
        FakeThoughts(thoughts), FakeTurns(turns), FakeMemories([]), CONFIG, owner()
    )
    [part] = await calibration.blocks()
    assert 'Denis answered "Good catch."' in part
