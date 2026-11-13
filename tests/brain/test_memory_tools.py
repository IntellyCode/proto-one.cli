import numpy as np
import pytest

from jarvis.brain.memory_tools import NOTHING_FOUND, OWNER_ONLY, MemoryTools
from jarvis.contracts import (
    Heard,
    HeardRun,
    IdentityBand,
    Memory,
    Person,
    TraceShown,
    TurnRecord,
)
from jarvis.memory.person_store import OWNER
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import turn

OWNER_PERSON = Person(
    person_id=OWNER, name="Denis", guest_number=None, created_ts=1.0, last_spoken_ts=None
)
ALEX = Person(person_id="P-2", name="Alex", guest_number=None, created_ts=1.0, last_spoken_ts=None)
GUEST = Person(
    person_id="guest-1", name=None, guest_number=1, created_ts=1.0, last_spoken_ts=None
)

OWNER_TURN = turn(
    "T-1", "C-1", 1000.0, "what do you know about me",
    speaker="user", channel="text", person_id=OWNER,
)
OWNER_VOICE_TURN = turn(
    "T-3", "C-1", 1000.0, "forget that",
    speaker="user", channel="voice", person_id=OWNER, utterance_id="U-2",
)
GUEST_TURN = turn(
    "T-2", "C-1", 1000.0, "forget that",
    speaker="user", channel="voice", person_id="guest-1", utterance_id="U-1",
)


def _earlier_turns(first_conversation: str = "C-1") -> list[TurnRecord]:
    """The three turns of the earlier-off-record tests, oldest first."""
    return [
        turn(
            "T-1", first_conversation, 10.0, "my card is 4111",
            speaker="user", channel="text", person_id=OWNER,
        ),
        turn("T-2", "C-1", 11.0, "I noted it.", speaker="assistant", channel="text"),
        turn(
            "T-3", "C-1", 12.0, "forget what I just said",
            speaker="user", channel="text", person_id=OWNER,
        ),
    ]

MEMORY = Memory(
    id="M-1",
    kind="fact",
    text="Alex takes the 7:10 train.",
    attrs={},
    importance=0.6,
    last_accessed_ts=1000.0,
    created_ts=1000.0,
    valid_from=1000.0,
    valid_to=None,
    supersedes_id=None,
    status="active",
    source_turn_ids=[],
    scope=None,
)


class FakeRepository:
    """In-memory `MemoryRepository` stand-in recording each call."""

    def __init__(self):
        self.forget_result: Memory | None = None
        self.restore_result: Memory | None = None
        self.correct_result: str | None = None
        self.pin_changed = False
        self.forgotten: list[tuple[str, float, str | None]] = []
        self.restored: list[tuple[str, float]] = []
        self.corrected: list[tuple[str, str, np.ndarray, str | None, float]] = []
        self.pinned: list[tuple[str, bool]] = []

    async def forget(self, memory_id: str, now: float, turn_id: str | None) -> Memory | None:
        """Records the call and returns the configured memory."""
        self.forgotten.append((memory_id, now, turn_id))
        return self.forget_result

    async def restore(self, memory_id: str, now: float) -> Memory | None:
        """Records the call and returns the configured memory."""
        self.restored.append((memory_id, now))
        return self.restore_result

    async def correct(
        self, memory_id: str, text: str, vector: np.ndarray, turn_id: str | None, now: float
    ) -> str | None:
        """Records the call and returns the configured id."""
        self.corrected.append((memory_id, text, vector, turn_id, now))
        return self.correct_result

    async def set_pin(self, memory_id: str, pinned: bool) -> bool:
        """Records the call and returns whether a row changed."""
        self.pinned.append((memory_id, pinned))
        return self.pin_changed


class FakeRetriever:
    """`Retriever` stand-in with the injection gate of `about`."""

    def __init__(self):
        self.memories: list[Memory] = []
        self.calls: list[tuple[str, dict[str, IdentityBand]]] = []

    async def about(self, person_id: str, present: dict[str, IdentityBand]) -> list[Memory]:
        """Records the call and returns the memories the injection rule admits."""
        self.calls.append((person_id, dict(present)))
        admitted = {pid for pid, band in present.items() if band == "known"}
        return [
            memory
            for memory in self.memories
            if memory.visibility == "shared" or memory.subject_id in admitted
        ]


class FakeTurns:
    """`TurnLog` stand-in over fixed records."""

    def __init__(self, records: list[TurnRecord]):
        self.records = {record.turn_id: record for record in records}
        self.off_record: list[str] = []

    async def get(self, turn_id: str) -> TurnRecord | None:
        """Returns the fixed record for `turn_id`, or None."""
        return self.records.get(turn_id)

    async def recent(self, n: int, before_ts: float | None = None) -> list[TurnRecord]:
        """Returns the last `n` fixed records that start before `before_ts`, oldest first."""
        records = [
            record
            for record in self.records.values()
            if before_ts is None or record.t_start < before_ts
        ]
        records.sort(key=lambda record: record.t_start)
        return records[-n:]

    async def set_off_record(self, turn_id: str) -> bool:
        """Records the mark and returns whether a row changed."""
        self.off_record.append(turn_id)
        return True


class FakePersons:
    """`PersonStore` stand-in over fixed people and aliases."""

    def __init__(self, people: list[Person], aliases: dict[str, list[str]] | None = None):
        self.people = people
        self.aliases = aliases or {}

    async def persons(self) -> list[Person]:
        """Returns the fixed people."""
        return list(self.people)

    async def get(self, person_id: str) -> Person | None:
        """Returns the fixed person with `person_id`, or None."""
        return next((person for person in self.people if person.person_id == person_id), None)

    async def names(self, person_id: str) -> list[str]:
        """Returns the stored name, the guest label and the aliases of `person_id`."""
        person = await self.get(person_id)
        if person is None:
            return []
        names = [] if person.name is None else [person.name]
        if person.guest_number is not None:
            names.append(f"Guest {person.guest_number}")
        return names + self.aliases.get(person_id, [])


class RecordingEmbedder(FakeEmbedder):
    """`FakeEmbedder` recording the texts it embeds as documents."""

    def __init__(self):
        self.documented: list[str] = []

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Records the texts and returns their vectors."""
        self.documented += texts
        return await super().documents(texts)


class FakeProvenance:
    """`Provenance` stand-in returning fixed lines and recording each trace."""

    def __init__(self):
        self.lines: list[str] = []
        self.calls: list[tuple[str, dict[str, IdentityBand], str]] = []

    async def trace(
        self, claim: str, present: dict[str, IdentityBand], turn_text: str
    ) -> list[str]:
        """Records the call and returns the fixed lines."""
        self.calls.append((claim, dict(present), turn_text))
        return list(self.lines)


class FakeOffRecord:
    """`OffRecord` stand-in holding the state and recording each switch."""

    def __init__(self):
        self.on = False
        self.switches: list[tuple[bool, float]] = []

    def switch(self, on: bool, now: float) -> bool:
        """Records the switch and returns whether the state changed."""
        self.switches.append((on, now))
        if on == self.on:
            return False
        self.on = on
        return True


class FakeBus:
    """`EventBus` stand-in recording every published event."""

    def __init__(self):
        self.events: list = []

    def publish(self, event) -> None:
        """Records the event."""
        self.events.append(event)


class FakeSpeakers:
    """`SpeakerRuns` stand-in over fixed `Heard` values by utterance."""

    def __init__(self):
        self.heard: dict[str, Heard] = {}

    def of(self, utterance_id: str | None) -> Heard | None:
        """Returns the fixed `Heard` for `utterance_id`, or None."""
        return None if utterance_id is None else self.heard.get(utterance_id)


class World:
    """The tools over their fakes, with the asking turn set by `turn_id`."""

    def __init__(self):
        self.memories = FakeRepository()
        self.retriever = FakeRetriever()
        self.turns = FakeTurns([OWNER_TURN, OWNER_VOICE_TURN, GUEST_TURN])
        self.persons = FakePersons([OWNER_PERSON, ALEX, GUEST])
        self.embedder = RecordingEmbedder()
        self.provenance = FakeProvenance()
        self.off_record = FakeOffRecord()
        self.bus = FakeBus()
        self.speakers = FakeSpeakers()
        self.speakers.heard["U-1"] = Heard(
            runs=[
                HeardRun(
                    person_id="guest-1", display="Guest 1", band="known", text="forget that",
                    start_ts=0.0, end_ts=1.0,
                )
            ]
        )
        self.speakers.heard["U-2"] = Heard(
            runs=[
                HeardRun(
                    person_id=OWNER, display="Denis", band="known", text="forget that",
                    start_ts=0.0, end_ts=1.0,
                )
            ]
        )
        self.turn_id: str | None = "T-1"
        self.tools = MemoryTools(
            self.memories,
            self.retriever,
            self.turns,
            self.persons,
            self.embedder,
            self.provenance,
            self.off_record,
            self.bus,
            lambda: ("C-1", self.turn_id),
            self.speakers,
            clock=lambda: 5000.0,
        )

    def handler(self, name: str):
        """Returns the handler of the tool called `name`."""
        return next(
            definition.handler for definition in self.tools.tools if definition.name == name
        )

    async def call(self, name: str, args: dict) -> str:
        """Calls the tool `name` with `args` and returns its text."""
        result = await self.handler(name)(args)
        return result["content"][0]["text"]


@pytest.fixture
def world() -> World:
    return World()


async def test_recall_about_lists_the_memories_about_a_person(world: World):
    world.retriever.memories = [MEMORY]
    assert await world.call("recall_about", {"person": "me"}) == (
        "fact M-1: Alex takes the 7:10 train."
    )
    assert world.retriever.calls == [(OWNER, {OWNER: "known"})]


async def test_recall_about_says_when_it_remembers_nothing(world: World):
    assert await world.call("recall_about", {"person": "Alex"}) == (
        "You remember nothing about Alex yet."
    )


async def test_recall_about_says_when_the_name_is_unknown(world: World):
    assert await world.call("recall_about", {"person": "Zoe"}) == "You know nobody called Zoe."


async def test_recall_about_asks_who_is_speaking_for_an_unidentified_speaker(world: World):
    world.turn_id = None
    assert await world.call("recall_about", {"person": "me"}) == (
        "Ask who is speaking: this turn has an unidentified speaker."
    )


async def test_recall_about_me_resolves_to_the_asking_person(world: World):
    world.turn_id = "T-2"
    await world.call("recall_about", {"person": "me"})
    assert world.retriever.calls == [("guest-1", {"guest-1": "known"})]


async def test_recall_about_a_guest_hides_their_private_memories_when_absent(world: World):
    world.retriever.memories = [
        MEMORY,
        MEMORY.model_copy(
            update={"id": "M-2", "text": "Guest 1 is visiting.", "subject_id": "guest-1",
                    "visibility": "private"}
        ),
    ]
    result = await world.call("recall_about", {"person": "Guest 1"})
    assert result == "fact M-1: Alex takes the 7:10 train."
    assert world.retriever.calls == [("guest-1", {OWNER: "known"})]


async def test_forget_reports_the_memory_it_forgot(world: World):
    world.memories.forget_result = MEMORY
    assert await world.call("forget", {"memory_id": "M-1"}) == (
        "Forgot M-1: Alex takes the 7:10 train."
    )
    assert world.memories.forgotten == [("M-1", 5000.0, "T-1")]


async def test_forget_says_when_no_active_memory_has_the_id(world: World):
    assert await world.call("forget", {"memory_id": "M-9"}) == (
        "No active memory M-9 that you can forget."
    )


async def test_forget_from_another_voice_changes_nothing(world: World):
    world.turn_id = "T-2"
    assert await world.call("forget", {"memory_id": "M-1"}) == OWNER_ONLY
    assert world.memories.forgotten == []


async def test_restore_reports_the_memory_it_restored(world: World):
    world.memories.restore_result = MEMORY
    assert await world.call("restore_memory", {"memory_id": "M-1"}) == (
        "Restored M-1: Alex takes the 7:10 train."
    )
    assert world.memories.restored == [("M-1", 5000.0)]


async def test_restore_says_when_no_forgotten_memory_has_the_id(world: World):
    assert await world.call("restore_memory", {"memory_id": "M-9"}) == "No forgotten memory M-9."


async def test_restore_from_another_voice_changes_nothing(world: World):
    world.turn_id = "T-2"
    assert await world.call("restore_memory", {"memory_id": "M-1"}) == OWNER_ONLY
    assert world.memories.restored == []


async def test_correct_memory_reports_the_new_version(world: World):
    world.memories.correct_result = "M-2"
    result = await world.call(
        "correct_memory", {"memory_id": "M-1", "text": "Alex takes the 6:40."}
    )
    assert result == "Corrected M-1; the new version is M-2."


async def test_correct_memory_says_when_no_active_memory_has_the_id(world: World):
    assert await world.call("correct_memory", {"memory_id": "M-9", "text": "New."}) == (
        "No active memory M-9 that you can correct."
    )


async def test_correct_memory_embeds_the_new_text(world: World):
    world.memories.correct_result = "M-2"
    await world.call("correct_memory", {"memory_id": "M-1", "text": "Alex takes the 6:40."})
    assert world.embedder.documented == ["Alex takes the 6:40."]
    memory_id, text = world.memories.corrected[0][0], world.memories.corrected[0][1]
    assert (memory_id, text) == ("M-1", "Alex takes the 6:40.")


async def test_correct_memory_from_another_voice_changes_nothing(world: World):
    world.turn_id = "T-2"
    assert await world.call("correct_memory", {"memory_id": "M-1", "text": "New."}) == OWNER_ONLY
    assert world.memories.corrected == []


async def test_unpin_releases_the_memory(world: World):
    world.memories.pin_changed = True
    assert await world.call("unpin", {"memory_id": "M-1"}) == "Unpinned M-1."
    assert world.memories.pinned == [("M-1", False)]


async def test_unpin_says_when_no_active_memory_has_the_id(world: World):
    assert await world.call("unpin", {"memory_id": "M-9"}) == "No active memory M-9."


async def test_unpin_from_another_voice_changes_nothing(world: World):
    world.turn_id = "T-2"
    assert await world.call("unpin", {"memory_id": "M-1"}) == OWNER_ONLY
    assert world.memories.pinned == []


async def test_off_record_switches_the_state(world: World):
    assert await world.call("off_record", {"on": True}) == (
        "Off the record until the owner asks to go back on or this conversation ends."
    )
    assert world.off_record.on is True
    assert await world.call("off_record", {"on": False}) == "Back on the record."
    assert world.off_record.on is False


async def test_going_off_the_record_marks_the_asking_turn(world: World):
    await world.call("off_record", {"on": True})
    assert world.turns.off_record == ["T-1"]


async def test_going_back_on_leaves_the_turn_as_recorded(world: World):
    world.off_record.on = True
    await world.call("off_record", {"on": False})
    assert world.turns.off_record == []


async def test_off_record_says_when_it_is_already_off(world: World):
    world.off_record.on = True
    assert await world.call("off_record", {"on": True}) == "Already off the record."
    assert world.turns.off_record == []


async def test_off_record_says_when_it_is_already_on(world: World):
    assert await world.call("off_record", {"on": False}) == "Already on the record."


async def test_off_record_from_another_voice_changes_nothing(world: World):
    world.turn_id = "T-2"
    assert await world.call("off_record", {"on": True}) == OWNER_ONLY
    assert world.off_record.switches == []


async def test_off_record_with_earlier_marks_the_turn_before_and_its_reply(world: World):
    world.turns.records = {record.turn_id: record for record in _earlier_turns()}
    world.turn_id = "T-3"
    assert await world.call("off_record", {"on": True, "earlier": True}) == (
        "Off the record, with the turn before this one, until the owner asks to go back on or "
        "this conversation ends."
    )
    assert world.turns.off_record == ["T-3", "T-1", "T-2"]


async def test_off_record_with_earlier_keeps_another_conversations_turns(world: World):
    world.turns.records = {record.turn_id: record for record in _earlier_turns("C-0")}
    world.turn_id = "T-3"
    await world.call("off_record", {"on": True, "earlier": True})
    assert world.turns.off_record == ["T-3", "T-2"]


async def test_off_record_without_earlier_marks_the_asking_turn_alone(world: World):
    world.turns.records = {record.turn_id: record for record in _earlier_turns()}
    world.turn_id = "T-3"
    await world.call("off_record", {"on": True})
    assert world.turns.off_record == ["T-3"]


async def test_trace_returns_the_lines_it_finds(world: World):
    world.provenance.lines = ["fact M-1: Alex takes the 7:10 train. | from a conversation on 4 Nov"]
    assert await world.call("trace", {"claim": "Alex prefers the morning train"}) == (
        "fact M-1: Alex takes the 7:10 train. | from a conversation on 4 Nov"
    )
    assert world.provenance.calls == [
        ("Alex prefers the morning train", {OWNER: "known"}, "what do you know about me")
    ]


async def test_trace_publishes_the_lines_it_returns(world: World):
    world.provenance.lines = ["fact M-1: Alex takes the 7:10 train. | from a conversation"]
    await world.call("trace", {"claim": "Alex prefers the morning train"})
    assert world.bus.events == [
        TraceShown(
            ts=5000.0,
            claim="Alex prefers the morning train",
            lines=["fact M-1: Alex takes the 7:10 train. | from a conversation"],
        )
    ]


async def test_trace_says_when_nothing_supports_the_claim(world: World):
    assert await world.call("trace", {"claim": "Alex prefers the morning train"}) == NOTHING_FOUND
    assert world.bus.events[0].lines == []
