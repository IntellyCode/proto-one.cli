from jarvis.brain.owner_turn import UNANSWERED, OwnerTurn
from tests.memory.samples import turn


class StubTurns:
    """`TurnLog` stand-in holding fixed turns by id."""

    def __init__(self, *records):
        self._records = {record.turn_id: record for record in records}

    async def get(self, turn_id: str):
        """Returns the turn with `turn_id`, or None."""
        return self._records.get(turn_id)

    async def since(self, ts: float, channel: str):
        """Returns the user turns of `channel` that start after `ts`."""
        return [
            record
            for record in self._records.values()
            if record.speaker == "user" and record.channel == channel and record.t_start > ts
        ]


def user(turn_id: str, t_start: float, channel: str = "voice"):
    return turn(turn_id, "C-1", t_start, "Yes.", speaker="user", channel=channel)


async def test_a_logged_turn_holds():
    owner = OwnerTurn(StubTurns(user("T-1", 10.0)))
    assert await owner.holds("T-1") is True
    assert await owner.holds("T-2") is False
    assert await owner.holds(None) is False


async def test_a_read_back_nobody_answered_has_no_confirming_turn():
    answer = await OwnerTurn(StubTurns()).confirmation(100.0)
    assert answer.turn_id is None
    assert answer.refusal == UNANSWERED


async def test_the_turn_after_the_read_back_confirms():
    turns = StubTurns(user("T-1", 50.0), user("T-2", 120.0))
    answer = await OwnerTurn(turns).confirmation(100.0)
    assert answer.turn_id == "T-2"
    assert answer.refusal is None


async def test_a_typed_answer_confirms():
    answer = await OwnerTurn(StubTurns(user("T-2", 120.0, "text"))).confirmation(100.0)
    assert answer.turn_id == "T-2"
    assert answer.refusal is None


async def test_the_latest_turn_after_the_read_back_confirms():
    turns = StubTurns(user("T-3", 130.0, "text"), user("T-2", 120.0))
    answer = await OwnerTurn(turns).confirmation(100.0)
    assert answer.turn_id == "T-3"
    assert answer.refusal is None
