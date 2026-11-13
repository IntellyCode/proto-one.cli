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


async def test_no_turn_id_is_not():
    assert await OwnerTurn(StubTurns(), None).holds(None) is False
