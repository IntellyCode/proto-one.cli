from jarvis.contracts.records.turn_record import TurnRecord
from jarvis.memory.person_store import OWNER


class HeardTurn:
    """Reads the raw words and the speaker of a recorded turn."""

    @staticmethod
    def raw(turn: TurnRecord) -> str:
        """Returns the turn's Parakeet words, or its text when it carries none."""
        return turn.raw_text or turn.text

    @staticmethod
    def speaker(turn: TurnRecord) -> str:
        """Returns the person who spoke `turn`, the owner for an unnamed speaker."""
        return turn.person_id or OWNER
