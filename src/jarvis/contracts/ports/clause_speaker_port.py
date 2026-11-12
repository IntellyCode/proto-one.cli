from collections.abc import AsyncIterator
from typing import Protocol

from jarvis.contracts.literals import HumourType
from jarvis.contracts.records.answer_unit import AnswerUnit
from jarvis.contracts.records.spoken_clause import SpokenClause


class ClauseSpeakerPort(Protocol):
    """Turns System 1's answer sentences into the clauses that are spoken."""

    @property
    def last_humour_types(self) -> list[HumourType]:
        """The humour types tagged in the latest spoken clauses, in clause order."""
        ...

    def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]:
        """Yields each answer sentence of `units` as a spoken clause."""
        ...
