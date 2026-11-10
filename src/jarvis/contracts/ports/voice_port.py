from collections.abc import AsyncIterator
from typing import Protocol

from jarvis.contracts.literals import HumourType
from jarvis.contracts.records.answer_unit import AnswerUnit
from jarvis.contracts.records.heard import Heard
from jarvis.contracts.records.spoken_clause import SpokenClause
from jarvis.contracts.records.thinking_paragraph import ThinkingParagraph

MindEvent = AnswerUnit | ThinkingParagraph


class VoicePort(Protocol):
    """The one voice that words every spoken clause of a turn.

    The words heard arrive as `Heard`, one run per speaker, in spoken order.
    """

    async def opening(self, heard: Heard) -> str:
        """Returns the short line spoken at commit from `heard`, empty when none is worded."""
        ...

    def draft(self, heard: Heard) -> None:
        """Starts drafting the turn's first line from `heard`, replacing any earlier draft."""
        ...

    def discard_draft(self) -> None:
        """Cancels the current draft and drops its line."""
        ...

    def speak(
        self, opener: str | None, heard: Heard, mind_events: AsyncIterator[MindEvent]
    ) -> AsyncIterator[SpokenClause]:
        """Yields the turn's clauses in spoken order, the opener first."""
        ...

    @property
    def last_humour_types(self) -> list[HumourType]:
        """Returns the humour types tagged in the latest spoken clauses, in clause order."""
        ...

    @property
    def connection_trouble(self) -> bool:
        """Returns whether the latest turn lost its connection while being worded."""
        ...

    def connection_line(self) -> str:
        """Returns the next connection-trouble line and records it as said."""
        ...
