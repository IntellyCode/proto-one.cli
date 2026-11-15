from jarvis.memory.person_store import OWNER
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.speaker_runs import SpeakerRuns


class OwnerTurn:
    """Tells whether a turn is the owner's own.

    A turn is the owner's own when it is typed, or when every run of it is the owner's voice
    with identity band `known`. `present` tells whether a conversation is open and its latest
    user turn, ended within a time limit, is the owner's own.
    """

    def __init__(self, turns: TurnLog, speakers: SpeakerRuns | None):
        self._turns = turns
        self._speakers = speakers

    async def present(self, conversation_id: str | None, within_s: float, now: float) -> bool:
        """Returns whether `conversation_id` is open and its latest user turn is the owner's own.

        The turn ended within `within_s` seconds of `now`.
        """
        turn = await self._turns.last_user_turn()
        return (
            conversation_id is not None
            and turn is not None
            and turn.conversation_id == conversation_id
            and now - turn.t_end <= within_s
            and await self.holds(turn.turn_id)
        )

    async def holds(self, turn_id: str | None) -> bool:
        """Returns whether `turn_id` is the owner's own turn."""
        if turn_id is None:
            return False
        turn = await self._turns.get(turn_id)
        if turn is None:
            return False
        if turn.channel == "text":
            return True
        heard = self._speakers.of(turn.utterance_id) if self._speakers else None
        if heard is None:
            return False
        return bool(heard.runs) and all(
            run.person_id == OWNER and run.band == "known" for run in heard.runs
        )
