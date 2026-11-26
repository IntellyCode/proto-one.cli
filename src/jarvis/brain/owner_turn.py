from jarvis.brain.confirmation import Confirmation
from jarvis.memory.turn_log import TurnLog

UNANSWERED = "the owner has yet to answer the read-back"


class OwnerTurn:
    """Reads the owner's turns: every user turn, typed or spoken, is his.

    `holds` tells whether a turn is in the turn log. `confirmation` names the owner's answer to a
    read-back: the latest user turn that starts after it, typed or spoken.
    """

    def __init__(self, turns: TurnLog):
        self._turns = turns

    async def holds(self, turn_id: str | None) -> bool:
        """Returns whether `turn_id` names a turn of the turn log."""
        return turn_id is not None and await self._turns.get(turn_id) is not None

    async def confirmation(self, read_ts: float) -> Confirmation:
        """Returns the owner's answer to the read-back that began at `read_ts`.

        The answer is the latest user turn that starts after `read_ts`.
        """
        turns = sorted(
            [*await self._turns.since(read_ts, "voice"), *await self._turns.since(read_ts, "text")],
            key=lambda turn: turn.t_start,
        )
        if not turns:
            return Confirmation(turn_id=None, refusal=UNANSWERED)
        return Confirmation(turn_id=turns[-1].turn_id, refusal=None)
