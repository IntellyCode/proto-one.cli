from jarvis.brain.owner_turn import OwnerTurn
from jarvis.contracts import Heard, HeardRun
from jarvis.memory.person_store import OWNER
from tests.memory.samples import turn


class StubTurns:
    """`TurnLog` stand-in holding fixed turns by id."""

    def __init__(self, *records):
        self._records = {record.turn_id: record for record in records}

    async def get(self, turn_id: str):
        """Returns the turn with `turn_id`, or None."""
        return self._records.get(turn_id)

    async def last_user_turn(self):
        """Returns the user turn with the latest `t_start`, or None."""
        user = [record for record in self._records.values() if record.speaker == "user"]
        return max(user, key=lambda record: record.t_start) if user else None


class StubSpeakers:
    """`SpeakerRuns` stand-in returning one fixed `Heard` for every utterance."""

    def __init__(self, heard: Heard | None):
        self._heard = heard

    def of(self, utterance_id: str | None):
        """Returns the fixed `Heard`."""
        return self._heard


def run(person_id: str, band: str) -> HeardRun:
    return HeardRun(
        person_id=person_id, display="Denis", band=band, text="Hello.", start_ts=1.0, end_ts=2.0
    )


async def test_a_typed_turn_is_the_owners():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).holds("T-1") is True


async def test_a_known_owner_voice_is_the_owners():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "known")]))
    assert await OwnerTurn(StubTurns(record), speakers).holds("T-1") is True


async def test_an_assumed_owner_voice_is_not():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "assumed")]))
    assert await OwnerTurn(StubTurns(record), speakers).holds("T-1") is False


async def test_a_turn_with_a_guest_run_is_not():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", utterance_id="U-1")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "known"), run("guest-1", "known")]))
    assert await OwnerTurn(StubTurns(record), speakers).holds("T-1") is False


async def test_the_owners_typed_turn_in_the_open_conversation_is_present():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).present("C-1", 600.0, 100.0) is True


async def test_a_guest_voice_last_is_absent():
    typed = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    guest = turn("T-2", "C-1", 2.0, "Hello.", speaker="user", utterance_id="U-2")
    speakers = StubSpeakers(Heard(runs=[run(OWNER, "known"), run("guest-1", "known")]))
    assert await OwnerTurn(StubTurns(typed, guest), speakers).present("C-1", 600.0, 100.0) is False


async def test_a_closed_conversation_is_absent():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).present(None, 600.0, 100.0) is False


async def test_a_turn_older_than_the_limit_is_absent():
    record = turn("T-1", "C-1", 1.0, "Hello.", speaker="user", channel="text")
    assert await OwnerTurn(StubTurns(record), None).present("C-1", 600.0, 1000.0) is False
